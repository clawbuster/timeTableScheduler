"""Exercise the browser API, its approval boundary and the shared resolution rules."""
import asyncio
import unittest
from datetime import timedelta
from zoneinfo import ZoneInfo

import httpx2
from googleapiclient.discovery import build

from agenda.calendars import GoogleCalendar, SQLiteCalendar
from agenda.domain import Proposal, Slot, wall
from agenda.evaluation import EXAMPLES, EXAMPLE_WEEK
from agenda.planning import find_slots, inspect, reviewed_selection
from agenda.replay import replay_model
from agenda.web import BrowserPlanner, create_app
from agenda.workflow import configure_sdk
from test_google_flow import CalendarWire

ZONE = ZoneInfo("Europe/Brussels")
TUESDAY = EXAMPLE_WEEK + timedelta(days=1)


def event(title, start="18:30", end="19:30", day=TUESDAY):
    return Slot(title, wall(day, start, ZONE), wall(day, end, ZONE))


def form(title, start="18:30", end="19:30"):
    return {"title": title, "date": TUESDAY.isoformat(), "start": start, "end": end, "location": "B.101"}


class BrowserTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        configure_sdk()
        self.cal = SQLiteCalendar()
        self.addCleanup(self.cal.close)
        self.planner = BrowserPlanner(self.cal, ZONE, model_factory=replay_model, demo=True)
        self.http = self.client(self.planner)
        self.addAsyncCleanup(self.http.aclose)

    def client(self, planner):
        return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=create_app(planner)),
                                  base_url="http://127.0.0.1", headers={"X-StudentAgenda": "1"})

    async def test_manual_conflict_rejects_original_and_accepts_explicit_slot_once(self):
        lab = self.cal.insert("lab", event("Industrial AI Lab", "18:00", "20:00"))
        data = (await self.http.post("/api/manual", json=form("Soccer practice"))).json()
        row = data["rows"][0]
        self.assertEqual(row["blockers"][0]["title"], "Industrial AI Lab")
        self.assertEqual(row["options"][0]["when"], "Tue 08 Dec 2026 20:00–21:00")
        for choice in ([], [[1, 0]], [[1, 99]], [[1, 1], [1, 1]]):
            response = await self.http.post("/api/apply", json={"review": data["review"], "choices": choice})
            self.assertEqual(response.status_code, 400)
        self.assertEqual(len((await self.http.get("/api/week")).json()["events"]), 1)
        body = {"review": data["review"], "choices": [[1, 1]]}
        a, b = await asyncio.gather(*(self.http.post("/api/apply", json=body) for _ in range(2)))
        self.assertEqual(a.json(), b.json())
        result = a.json()["receipts"][0]
        self.assertEqual(result["status"], "created")
        self.assertEqual(self.cal.get(result["event_id"]).slot.start, wall(TUESDAY, "20:00", ZONE))
        self.assertEqual(self.cal.get(lab.id), lab)
        self.assertEqual((await self.http.post("/api/manual", json=form("Soccer practice"))).json()["rows"][0]["status"], "duplicate")

    async def test_pdf_upload_conflict_to_google_then_png_reimport(self):
        wire = CalendarWire()
        cal = GoogleCalendar(build("calendar", "v3", http=wire, static_discovery=True), "test", ZONE)
        cal.insert("appointment", event("Campus visit", "18:00", "20:00"))
        planner = BrowserPlanner(cal, ZONE, model_factory=replay_model)
        async with self.client(planner) as client:
            async def upload(suffix):
                path = EXAMPLES / f"timetable.{suffix}"
                req = await client.post("/api/timetable", params={"name":path.name, "week":EXAMPLE_WEEK.isoformat()},
                                        content=path.read_bytes())
                self.assertEqual(req.status_code, 200, req.text)
                return req.json()
            review = await upload("pdf")
            lab = next(r for r in review["rows"] if r["title"] == "Industrial AI Lab")
            self.assertEqual(lab["blockers"][0]["title"], "Campus visit")
            self.assertIn("Availability agent → Resolution agent", review["trace"])
            self.assertEqual(len(wire.writes), 1)  # Only the test fixture has written.
            result = await client.post("/api/apply", json={"review":review["review"], "choices":[[lab["row"], 1]]})
            receipt = result.json()["receipts"][0]
            self.assertEqual(receipt["status"], "created")
            self.assertEqual(wire.writes[-1][0], "POST")
            self.assertEqual(wire.events[receipt["event_id"]]["start"]["dateTime"], lab["options"][0]["start"])
            again = await upload("png")
            self.assertEqual(next(r for r in again["rows"] if r["title"] == lab["title"])["status"], "duplicate")
            self.assertEqual(len(wire.writes), 2)

    async def test_external_booking_between_review_and_apply_is_named(self):
        review = self.planner.manual(form("Study group"))
        self.cal.insert("new", event("New appointment"))
        saved = await self.planner.apply(review["review"], [(1, 0)])
        self.assertEqual(saved["receipts"][0]["status"], "conflict")
        self.assertIn("New appointment", saved["receipts"][0]["detail"])
        self.assertTrue(self.planner.manual(form("Study group"))["rows"][0]["options"])

    async def test_move_keeps_id_and_checks_reviewed_version(self):
        old = self.cal.insert("soccer", event("Soccer practice",day=TUESDAY+timedelta(days=1)))
        self.cal.insert("lab", event("Industrial AI Lab", "18:00", "20:00"))
        data = dict(form("Ignored browser title"), eventId=old.id, version=old.version)
        review = self.planner.manual(data)
        self.assertEqual(review["rows"][0]["title"], old.slot.title)
        result = await self.planner.apply(review["review"], [(1, 1)])
        self.assertEqual(result["receipts"][0]["event_id"], old.id)
        self.assertEqual(result["receipts"][0]["status"], "moved")
        self.assertEqual((await self.http.post("/api/manual", json=data)).status_code, 409)
        updated = self.cal.get(old.id)
        second = self.planner.manual(dict(data, version=updated.version))
        self.assertNotIn(updated.slot.start.astimezone(ZONE).isoformat(),
                         [v["start"] for v in second["rows"][0]["options"]])

    async def test_week_ahead_and_no_slot(self):
        for i in range(7):
            self.cal.insert(f"busy{i}", event(f"Conference {i}", "08:00", "22:00", TUESDAY+timedelta(days=i)))
            if i == 0:
                row = self.planner.manual(form("Study"))["rows"][0]
                self.assertEqual(row["options"][0]["when"], "Wed 09 Dec 2026 08:00–09:00")
        self.assertFalse(self.planner.manual(form("Study"))["rows"][0]["options"])

    async def test_conflicts_in_one_upload_and_overlapping_alternative_choices(self):
        s = self.planner._session(EXAMPLE_WEEK)
        s.proposals = [Proposal(event(title), "timetable") for title in ("Lab", "Seminar", "Study", "Study")]
        inspect(s); find_slots(s); s.reviewed = True
        self.assertEqual([r.status for r in s.rows], ["ready", "conflict", "conflict", "duplicate"])
        self.assertEqual(s.rows[1].blockers[0].title, "Lab")
        self.assertFalse(s.rows[1].alternatives[0].overlaps(s.rows[2].alternatives[0]))
        self.assertEqual(len(reviewed_selection(s, [(1,0),(2,1),(3,1)])), 3)
        # Two valid individual options can still clash with each other in one selection.
        s.rows[2].alternatives.append(s.rows[2].proposal.slot.at(s.rows[1].alternatives[0].start))
        with self.assertRaisesRegex(ValueError, "overlaps"):
            reviewed_selection(s, [(2,1),(3,len(s.rows[2].alternatives))])

    async def test_unreadable_live_upload_returns_actionable_error(self):
        planner = BrowserPlanner(self.cal, ZONE, model_factory=replay_model)
        async with self.client(planner) as client:
            for ext in ("pdf", "png"):
                response = await client.post("/api/timetable", params={"name": "unreadable." + ext}, content=b"bad")
                self.assertEqual(response.status_code, 400)
                self.assertIn("could not be opened", response.json()["error"])
        self.assertEqual(self.planner.week(None)["events"], [])

    async def test_bad_input_and_expired_review(self):
        bad = await self.http.post("/api/timetable", params={"name":"x.exe"},content=b"123")
        self.assertEqual(bad.status_code, 400)
        gap = dict(form("DST"), date="2026-03-29", start="02:30", end="04:00")
        self.assertEqual((await self.http.post("/api/manual", json=gap)).status_code, 400)
        self.assertEqual((await self.http.post("/api/manual", json=form("Test"), headers={"Origin":"https://example.net"})).status_code, 403)
        over = dict(form("Overnight", "23:30", "01:00"), endDate="2026-12-09")
        review = self.planner.manual(over)
        self.assertEqual(review["rows"][0]["status"], "ready")
        self.planner.reviews[review["review"]].opened -= 1801
        self.assertEqual((await self.http.post("/api/apply", json={"review":review["review"],"choices":[[1,0]]})).status_code, 409)
