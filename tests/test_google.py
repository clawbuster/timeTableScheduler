"""Exercise actual Google discovery-generated HTTP requests with in-memory replies."""
import json
import unittest
from datetime import date
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import httplib2
from googleapiclient.discovery import build

from agenda.calendars import GoogleCalendar
from agenda.domain import ExistingID, Slot, StaleEvent, wall


class Transport:
    def __init__(self):
        self.calls = []
        self.replies = []

    def request(self, uri, method="GET", body=None, headers=None, **kwargs):
        self.calls.append((method, urlparse(uri), json.loads(body) if body else None,
                           {k.lower(): v for k, v in (headers or {}).items()}))
        status, data = self.replies.pop(0)
        return httplib2.Response({"status": str(status), "content-type": "application/json"}), json.dumps(data).encode()


class GoogleContractTests(unittest.TestCase):
    def setUp(self):
        self.http = Transport()
        api = build("calendar", "v3", http=self.http, static_discovery=True)
        self.zone = ZoneInfo("Europe/Brussels")
        self.cal = GoogleCalendar(api, "student@example.test", self.zone)
        self.day = date(2026, 12, 8)
        self.slot = Slot("Practice", wall(self.day, "20:00", self.zone), wall(self.day, "21:00", self.zone), "Gym")
        self.item = dict(id=self.slot.import_id, etag='"v1"', summary="Practice", location="Gym",
                         start=dict(dateTime="2026-12-08T20:00:00+01:00"), end=dict(dateTime="2026-12-08T21:00:00+01:00"),
                         htmlLink="https://calendar.google.com/example")

    def test_insert_then_conditional_patch(self):
        self.http.replies = [(200, self.item), (200, dict(self.item, etag='"v2"'))]
        created = self.cal.insert(self.slot.import_id, self.slot)
        moved = self.cal.move(created.id, self.slot, created.version)
        self.assertEqual(self.http.calls[0][0], "POST")
        self.assertEqual(self.http.calls[0][2]["id"], self.slot.import_id)
        self.assertEqual(self.http.calls[0][2]["start"]["timeZone"], self.zone.key)
        method, url, body, headers = self.http.calls[1]
        self.assertEqual(method, "PATCH")
        self.assertTrue(url.path.endswith("/events/" + created.id))
        self.assertEqual(set(body), {"start", "end"})
        self.assertEqual(headers["if-match"], '"v1"')
        self.assertEqual(moved.id, created.id)

    def test_pagination_all_day_transparency_and_declined(self):
        whole = dict(self.item, id="allday", start={"date": "2026-12-08"}, end={"date": "2026-12-09"})
        self.http.replies = [
            (200, {"timeZone": "America/New_York", "items": [whole, dict(self.item, status="cancelled")],
                   "nextPageToken": "next"}),
            (200, {"items": [dict(self.item, transparency="transparent"),
                             dict(self.item, id="declined", attendees=[{"self": True, "responseStatus": "declined"}])]})]
        rows = self.cal.between(wall(self.day, "00:00", self.zone), wall(date(2026, 12, 9), "00:00", self.zone))
        self.assertEqual(len(rows), 3)
        full = next(e for e in rows if e.id == "allday")
        self.assertTrue(full.busy and full.all_day)
        self.assertEqual(full.slot.start.hour, 5)
        self.assertFalse(any(e.busy for e in rows if e.id != "allday"))
        q = parse_qs(self.http.calls[1][1].query)
        self.assertEqual(q["pageToken"], ["next"])
        self.assertEqual(q["singleEvents"], ["true"])
        self.assertIn("timeMin", q)
        self.assertIn("timeMax", q)

    def test_404_409_and_412(self):
        err = {"error": {"message": "test"}}
        self.http.replies = [(404, err), (409, err), (200, self.item), (412, err)]
        self.assertIsNone(self.cal.get("missing"))
        with self.assertRaises(ExistingID):
            self.cal.insert(self.slot.import_id, self.slot)
        with self.assertRaises(StaleEvent):
            self.cal.move(self.slot.import_id, self.slot, '"v1"')
