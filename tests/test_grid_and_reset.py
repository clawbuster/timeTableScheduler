"""Grid validation and calendar reset. All titles, dates and service replies are fixtures."""
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

import httpx2
from googleapiclient.discovery import build
from PIL import Image, ImageDraw

from agenda.calendars import GoogleCalendar, SQLiteCalendar, SOURCE, RECORD
from agenda.domain import Slot, VisualPage, VisualRow, wall
from agenda.grid import grid_hint
from agenda.replay import replay_model
from agenda.vision import convert, jpeg_url, page_drafts
from agenda.web import BrowserPlanner, create_app
from agenda.workflow import configure_sdk
from test_google import Transport
from test_google_flow import CalendarWire

ZONE = ZoneInfo("Europe/Brussels")
MON = date(2026, 12, 7)
OLD = MON - timedelta(days=7)


def page(*updates):
    base = VisualRow(title="Methods", date_iso=None, weekday="Monday", start_time="13:00",
                     end_time="15:00", location=None, week_rule="all", evidence="Methods", uncertainty=None)
    return VisualPage(first_date_iso="2026-12-06", warnings=[],
                      rows=[base.model_copy(update=u) for u in updates])


def slot(title="Lab", day=MON):
    return Slot(title, wall(day, "12:00", ZONE), wall(day, "13:00", ZONE))


class GridTests(unittest.TestCase):
    def test_harmless_notes_keep_all_occurrences(self):
        notes = ("No further uncertainty visible.", "Lecturer text is truncated.",
                 "Title and room text are truncated in the visible event block.",
                 "The lower part of the event is cut off, so the room is not visible.")
        p = page(*({"uncertainty": n} for n in notes))
        items, warnings = convert(p, 1, OLD, ZONE)
        self.assertEqual(len(items), 4)
        self.assertEqual(len(warnings), 3)
        self.assertEqual(items[0].slot.start, wall(MON, "13:00", ZONE))

    def test_cropped_and_uncertain_rows_survive_in_editor_only(self):
        p = page({"uncertainty":"Room cropped and end time faint"}, {"time_basis":"grid"},
                 {"start_time":None}, {"date_iso":"2026-11-30"}, {"week_rule":"unclear"})
        self.assertFalse(convert(p, 1, OLD, ZONE)[0])
        drafts, _ = page_drafts(p, 1, OLD, ZONE)
        self.assertEqual(len(drafts), 5)
        self.assertIn("faint", drafts[0].issue)
        self.assertTrue(drafts[1].estimated)
        self.assertEqual((drafts[2].start, drafts[2].end), ("", "15:00"))
        self.assertIn("outside", drafts[3].issue)
        self.assertTrue(drafts[4].issue)

    def test_cross_year_sunday_start_and_weekday_abbreviations(self):
        p = page({"weekday":"Sun"}, {"weekday":"Tue."}, {"weekday":"Sat"})
        p.first_date_iso = "2026-12-27"
        drafts, notes = page_drafts(p, 1, OLD, ZONE, grid_count=4)
        self.assertEqual([d.date for d in drafts], ["2026-12-27", "2026-12-29", "2027-01-02"])
        self.assertIn("missing events", notes[0])

    def test_dark_grid_parallel_and_quarter_hour_borders(self):
        # Draw a generic fixture so the tests contain no student's actual timetable.
        im = Image.new("RGB", (400, 410), (29, 35, 40))
        draw = ImageDraw.Draw(im)
        for y in range(56, 380, 40):
            draw.line((30, y, 395, y), fill=(55, 60, 65))
        for x, top, bottom in [(80, 56, 136), (80, 136, 216), (140, 136, 216), (200, 146, 226)]:
            draw.rectangle((x, top + 2, x + 3, bottom - 2), fill=(120, 164, 190))
        hint, count = grid_hint(jpeg_url(im))
        self.assertEqual(count, 4)
        self.assertEqual(hint.count("+2 to +4"), 2)
        self.assertIn("+2.25 to +4.25", hint)
        self.assertEqual(grid_hint(jpeg_url(Image.new("RGB", im.size, "white"))), ("", 0))


class EditorTests(unittest.IsolatedAsyncioTestCase):
    async def test_verified_selection_rechecks_parallel_sessions_without_reupload(self):
        configure_sdk()
        cal = SQLiteCalendar()
        self.addCleanup(cal.close)
        planner = BrowserPlanner(cal, ZONE, model_factory=replay_model)
        p = page({"title":"Module A"}, {"title":"Module B"}, {"weekday":"Tue", "end_time":None})
        with patch("agenda.web.read_drafts", return_value=page_drafts(p, 1, OLD, ZONE, grid_count=3)) as read:
            data = await planner.timetable(Path("test.webp"), OLD.isoformat())
            self.assertEqual(data["week"], MON.isoformat())
            self.assertTrue(data["needsCheck"])
            self.assertNotIn("review", data)
            rows = [{k:d[k] for k in ("title", "date", "start", "end", "evidence")} for d in data["drafts"]]
            with self.assertRaisesRegex(ValueError, "missing"):
                await planner.check_rows({"rows": rows})
            rows[-1]["end"] = "14:15"
            review = await planner.check_rows({"rows": rows})
            self.assertEqual(review["rows"][1]["blockers"][0]["title"], "Module A")
            self.assertFalse(cal.owned_entries(None))
            await planner.apply(review["review"], [(1, 0), (3, 0)])
            self.assertEqual(len(cal.owned_entries(None)), 2)
            self.assertEqual(read.call_count, 1)


def google(wire):
    return GoogleCalendar(build("calendar", "v3", http=wire, static_discovery=True), "primary", ZONE)


class ResetTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.wire = CalendarWire()
        self.cal = google(self.wire)
        self.planner = BrowserPlanner(self.cal, ZONE, model_factory=replay_model)
        self.client = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=create_app(self.planner)),
                                       base_url="http://127.0.0.1", headers={"X-StudentAgenda": "1"})
        self.addAsyncCleanup(self.client.aclose)

    def add(self, title, day=MON):
        s = slot(title, day)
        return self.cal.insert(s.import_id, s)

    async def test_preview_confirmation_scope_and_unrelated_events(self):
        current, old = self.add("Recent"), self.add("Older", OLD)
        personal = self.cal.insert("other", slot("Recent"))
        week = {"scope":"week", "week":MON.isoformat()}
        plan = (await self.client.post("/api/fresh-preview", json=week)).json()
        self.assertEqual([e["title"] for e in plan["entries"]], ["Recent"])
        self.assertEqual(len(self.planner.fresh_preview({"scope":"all"})["entries"]), 2)
        self.assertTrue(self.cal.get(current.id))  # Previews leave the calendar alone.
        url = "/api/fresh-confirm"
        for invalid in ({"preview":plan["preview"]}, {"confirm":"true", "preview":plan["preview"]},
                        {"confirm":True, "ids":[personal.id]}):
            self.assertEqual((await self.client.post(url, json=invalid)).status_code, 400)
        payload = {"confirm":True, "preview":plan["preview"], "ids":[personal.id], "scope":"all"}
        rsp = await self.client.post(url, json=payload)
        self.assertEqual(rsp.json()["results"][0]["status"], "deleted")
        self.assertIsNone(self.cal.get(current.id))
        self.assertTrue(self.cal.get(old.id))
        self.assertTrue(self.cal.get(personal.id))
        self.assertEqual((await self.client.post(url, json=payload)).status_code, 409)

    async def test_skip_changed_or_shared_since_preview(self):
        a, b, c = self.add("Changed"), self.add("Guests"), self.add("OK")
        key = self.planner.fresh_preview({"scope":"all"})["preview"]
        self.wire.events[a.id].update(etag='"v2"')
        self.wire.events[b.id].update(attendees=[{"email":"guest@example.test"}])
        result = await self.planner.fresh_confirm({"preview":key, "confirm":True})
        self.assertEqual({r["title"]:r["status"] for r in result["results"]},
                         {"Changed":"changed", "Guests":"protected", "OK":"deleted"})
        self.assertFalse(self.cal.get(c.id))

    async def test_expired_preview_and_wrong_origin_are_refused(self):
        a = self.add("A")
        key = self.planner.fresh_preview({"scope":"all"})["preview"]
        data = {"preview":key, "confirm":True}
        response = await self.client.post("/api/fresh-confirm", json=data, headers={"Origin":"https://example.test"})
        self.assertEqual(response.status_code, 403)
        with patch("agenda.web.monotonic", return_value=self.planner.removals[key].opened + 601):
            self.assertEqual((await self.client.post("/api/fresh-confirm", json=data)).status_code, 409)
        self.assertTrue(self.cal.get(a.id))

    async def test_reimport_after_deletion_and_second_import_after_move(self):
        old = self.add("Lab")
        self.assertEqual(self.cal.delete_owned(old), "deleted")
        # Simulate Google retaining the ID with status cancelled, then a server restart.
        planner = BrowserPlanner(google(self.wire), ZONE)
        data = dict(title="Lab", date=MON.isoformat(), start="12:00", end="13:00")
        review = planner.manual(data)
        result = await planner.apply(review["review"], [(1,0)])
        rec = result["receipts"][0]
        self.assertEqual(rec["status"], "created")
        fresh = self.cal.get(rec["event_id"])
        self.assertNotEqual(fresh.id, old.id)
        self.assertEqual(self.wire.events[fresh.id]["extendedProperties"]["private"],
                         {SOURCE:old.id, RECORD:fresh.id})
        self.cal.move(fresh.id, slot("Lab", OLD), fresh.version)
        self.assertEqual(planner.manual(data)["rows"][0]["status"], "duplicate")
        self.assertEqual([e.id for e in planner.calendar.owned_entries(None)], [fresh.id])

    async def test_legacy_key_exact_match_only_and_exclusions(self):
        legacy = self.add("Legacy")
        del self.wire.events[legacy.id]["extendedProperties"]
        moved = self.add("Old change", OLD)
        del self.wire.events[moved.id]["extendedProperties"]
        self.cal.move(moved.id, slot("Old change"), moved.version)
        for title, fields in (("Recurring", {"recurrence":["RRULE:FREQ=WEEKLY"]}),
                              ("Instance", {"recurringEventId":"other"}),
                              ("Shared", {"attendeesOmitted":True}),
                              ("Invitation", {"organizer":{"self":False}}),
                              ("All day", {"start":{"date":"2026-12-07"}, "end":{"date":"2026-12-08"}}),
                              ("Copied", {"extendedProperties":{"private":{RECORD:"wrong", SOURCE:legacy.id}}})):
            self.wire.events[self.add(title).id].update(fields)
        entries = self.planner.fresh_preview({"scope":"all"})["entries"]
        self.assertEqual([e["title"] for e in entries], ["Legacy"])
        self.assertTrue(entries[0]["legacy"])

    def test_google_paginated_unexpanded_preview_and_conditional_delete_race(self):
        a = self.add("Task")
        raw = self.wire.events[a.id]
        http = Transport()
        cal = google(http)
        http.replies = [(200, {"nextPageToken":"next"}), (200, {"items":[raw]}),
                        (200, raw), (412, {"error":{"message":"changed"}})]
        expected = cal.owned_entries(None)[0]
        self.assertEqual(cal.delete_owned(expected), "changed")
        q = parse_qs(http.calls[1][1].query)
        self.assertEqual(q["pageToken"], ["next"])
        self.assertEqual(q["singleEvents"], ["false"])
        self.assertEqual(http.calls[-1][0], "DELETE")
        self.assertEqual(http.calls[-1][3]["if-match"], a.version)

    async def test_partial_removal_reports_unconfirmed_and_continues(self):
        self.add("A")
        self.add("B")
        key = self.planner.fresh_preview({"scope":"all"})["preview"]
        real_delete = self.cal.delete_owned
        def fail_one(expected):
            if expected.slot.title == "A":
                raise TimeoutError("Interrupted")
            return real_delete(expected)
        with patch.object(self.cal, "delete_owned", fail_one):
            result = await self.planner.fresh_confirm({"preview":key, "confirm":True})
        self.assertEqual({r["title"]:r["status"] for r in result["results"]},
                         {"A":"unconfirmed", "B":"deleted"})


class SQLiteUpgradeTests(unittest.TestCase):
    def test_old_table_migration_and_fresh_versions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.db"
            s = slot()
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE events (id TEXT PRIMARY KEY, title TEXT, start TEXT, "
                       "end TEXT, location TEXT, version INTEGER)")
            db.execute("INSERT INTO events VALUES (?,?,?,?,?,1)",
                       (s.import_id, s.title, s.start.isoformat(), s.end.isoformat(), ""))
            db.commit()
            db.close()
            cal = SQLiteCalendar(path)
            try:
                original = cal.owned_entries(None)[0]
                self.assertEqual(original.origin, "legacy")
                self.assertEqual(cal.delete_owned(original), "deleted")
                recreated = cal.insert(original.id, s)
                self.assertEqual(cal.delete_owned(original), "changed")
                moved = cal.move(recreated.id, slot(day=OLD), recreated.version)
                self.assertEqual(moved.origin, "marked")
                self.assertEqual(cal.delete_owned(moved), "deleted")
            finally:
                cal.close()
