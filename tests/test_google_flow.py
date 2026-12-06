"""Exercise the complete SDK import and change flow up to Google Calendar's HTTP boundary."""
import io
import json
import unittest
from contextlib import redirect_stdout
from urllib.parse import parse_qs, unquote, urlparse
from zoneinfo import ZoneInfo

import httplib2
from googleapiclient.discovery import build

from agenda.calendars import GoogleCalendar
from agenda.domain import Session
from agenda.evaluation import EXAMPLES, EXAMPLE_WEEK
from agenda.replay import SAMPLE_REQUEST, replay_model
from agenda.workflow import Workflow, configure_sdk
from main import demo_answers, import_file, review_and_apply


class CalendarWire:
    """Small HTTP fixture for a single Europe/Brussels example week."""
    def __init__(self):
        self.events = {}
        self.writes = []

    @staticmethod
    def reply(status, data):
        return httplib2.Response({"status": str(status), "content-type": "application/json"}), json.dumps(data).encode()

    def request(self, uri, method="GET", body=None, headers=None, **kwargs):
        from datetime import datetime
        url = urlparse(uri)
        last = unquote(url.path.split("/")[-1])
        if method == "GET" and last == "events":
            q = parse_qs(url.query)
            matching = [e for e in self.events.values() if e.get("status") != "cancelled"]
            if "timeMin" in q:
                lo = datetime.fromisoformat(q["timeMin"][0])
                hi = datetime.fromisoformat(q["timeMax"][0])
                matching = [e for e in matching if datetime.fromisoformat(e["start"]["dateTime"]) < hi
                            and datetime.fromisoformat(e["end"]["dateTime"]) > lo]
            if "privateExtendedProperty" in q:
                field, value = q["privateExtendedProperty"][0].split("=", 1)
                matching = [e for e in matching if e.get("extendedProperties", {}).get("private", {}).get(field) == value]
            return self.reply(200, {"timeZone": "Europe/Brussels", "items": matching})
        if method == "GET":
            item = self.events.get(last)
            return self.reply(200, item) if item else self.reply(404, {"error": {"message": "Not found"}})
        if method == "DELETE":
            if {k.lower(): v for k, v in headers.items()}.get("if-match") != self.events[last]["etag"]:
                return self.reply(412, {"error": {"message": "Stale event"}})
            self.events[last] = {"id": last, "status": "cancelled"}
            self.writes.append((method, last, None))
            return self.reply(204, {})
        data = json.loads(body)
        if method == "POST":
            key = data["id"]
            if key in self.events:
                return self.reply(409, {"error": {"message": "Reserved ID"}})
            self.events[key] = {**data, "etag": '"v1"'}
        elif method == "PATCH":
            key = last
            if {k.lower(): v for k, v in headers.items()}.get("if-match") != self.events[key]["etag"]:
                return self.reply(412, {"error": {"message": "Stale event"}})
            self.events[key].update(data, etag='"v2"')
        else:
            raise AssertionError(f"Unexpected API method {method}")
        self.writes.append((method, key, data))
        return self.reply(200, self.events[key])


class FullGoogleFlow(unittest.IsolatedAsyncioTestCase):
    async def test_scanned_pdf_to_google_insert_then_conflicting_move_to_patch(self):
        configure_sdk()
        wire = CalendarWire()
        service = build("calendar", "v3", http=wire, static_discovery=True)
        zone = ZoneInfo("Europe/Brussels")
        cal = GoogleCalendar(service, "demo@example.test", zone)

        def new():
            return Session(cal, zone, EXAMPLE_WEEK, lambda _: None)

        async with replay_model() as model:
            flow = Workflow(model)
            initial = new()
            await import_file(model, initial, EXAMPLES / "timetable.pdf")
            with redirect_stdout(io.StringIO()):
                await review_and_apply(flow, initial, flow.availability, "Review timetable.", ask=demo_answers("all"))
                soccer = next(r.event_id for r in initial.receipts if r.title == "Soccer practice")
                changed = new()
                await review_and_apply(flow, changed, flow.change, SAMPLE_REQUEST, ask=demo_answers("1", "y"))
                again = new()
                await import_file(model, again, EXAMPLES / "timetable.png")
                await review_and_apply(flow, again, flow.availability, "Review timetable.", preview=True)
        self.assertEqual([v[0] for v in wire.writes], ["POST"] * 5 + ["PATCH"])
        self.assertEqual(wire.writes[-1][1], soccer)
        self.assertEqual(wire.events[soccer]["start"]["dateTime"], "2026-12-08T20:00:00+01:00")
        self.assertEqual(wire.events[soccer]["end"]["dateTime"], "2026-12-08T21:00:00+01:00")
        self.assertEqual(wire.events[soccer]["location"], "Sports hall")
        self.assertIn("Industrial AI Lab", changed.rows[0].detail)
        self.assertTrue(all(r.status == "duplicate" for r in again.rows))
