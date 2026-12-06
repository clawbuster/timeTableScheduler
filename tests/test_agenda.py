import io
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from agenda.calendars import SQLiteCalendar
from agenda.domain import MoveRequest, Proposal, Session, Slot, VisualPage, VisualRow, wall, week_window
from agenda.planning import commit, find_slots, inspect, prepare_move
from agenda.terminal import approve
from agenda.vision import convert

ZONE = ZoneInfo("Europe/Brussels")
MON = date(2026, 12, 7)


def slot(title, offset=0, start="10:00", end="11:00"):
    day = MON + timedelta(days=offset)
    return Slot(title, wall(day, start, ZONE), wall(day, end, ZONE))


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.cal = SQLiteCalendar()
        self.addCleanup(self.cal.close)
        self.s = Session(self.cal, ZONE, MON, lambda _: None)

    def agenda(self, *items):
        self.s.proposals = [Proposal(x, "test source") for x in items]
        inspect(self.s)
        self.s.reviewed = True

    def test_pending_overlap_and_touching_intervals(self):
        self.agenda(slot("A"), slot("B", start="10:55", end="12:00"),
                    slot("C", start="11:00", end="12:00"))
        self.assertEqual([r.status for r in self.s.rows], ["ready", "conflict", "ready"])
        self.assertIn("A (", self.s.rows[1].detail)

    def test_duplicate_source_and_existing_event(self):
        a = slot("A")
        self.cal.insert("manual", a)
        b = slot("B", 1)
        self.agenda(a, b, b)
        self.assertEqual([r.status for r in self.s.rows], ["duplicate", "ready", "duplicate"])

    def test_selection_and_cancel(self):
        a, b = slot("A"), slot("B", 1)
        self.agenda(a, b)
        self.assertFalse(approve(self.s, lambda _: ""))
        self.assertIsNone(self.cal.get(a.import_id))
        self.assertTrue(approve(self.s, lambda _: "2"))
        commit(self.s)
        self.assertIsNone(self.cal.get(a.import_id))
        self.assertEqual(self.cal.get(b.import_id).slot, b)

    def test_unapproved_commit_is_rejected(self):
        self.agenda(slot("A"))
        with self.assertRaises(ValueError):
            commit(self.s)
        self.assertEqual(self.cal.between(*week_window(MON, ZONE)), [])

    def test_busy_after_approval_is_caught(self):
        a = slot("A")
        self.agenda(a)
        approve(self.s, lambda _: "all")
        self.cal.insert("manual", slot("New booking"))
        commit(self.s)
        self.assertEqual(self.s.receipts[0].status, "conflict")
        self.assertIsNone(self.cal.get(a.import_id))

    def test_source_ambiguity_requires_human_choice(self):
        a = self.cal.insert("a", slot("Soccer practice"))
        b = self.cal.insert("b", slot("Soccer practice", 2))
        request = MoveRequest(title_query="soccer", source_date=None, target_date="2026-12-10",
                              target_start=None, target_end=None)
        prepare_move(self.s, request)
        self.assertEqual(self.s.proposals, [])
        self.s.choose_event = lambda choices: choices[1]
        prepare_move(self.s, request)
        self.assertEqual(self.s.proposals[0].id, b.id)
        self.assertNotEqual(self.s.proposals[0].id, a.id)

    def test_time_only_keeps_day_and_duration(self):
        self.cal.insert("a", slot("Seminar"))
        prepare_move(self.s, MoveRequest(title_query="seminar", source_date=None, target_date=None,
                                        target_start="16:30", target_end=None))
        self.assertEqual(self.s.proposals[0].slot, slot("Seminar", start="16:30", end="17:30"))

    def test_source_changed_after_review(self):
        a = self.cal.insert("a", slot("A"))
        self.s.proposals = [Proposal(slot("A", 1), "source", a)]
        inspect(self.s)
        self.s.reviewed = True
        with redirect_stdout(io.StringIO()):
            self.assertTrue(approve(self.s, lambda _: "yes"))
        self.cal.move(a.id, slot("A", 3), a.version)
        commit(self.s)
        self.assertEqual(self.s.receipts[0].status, "stale")
        self.assertEqual(self.cal.get(a.id).slot, slot("A", 3))

    def test_no_feasible_alternative(self):
        a = self.cal.insert("a", slot("Practice", 2))
        self.cal.insert("b", slot("Conference", 1, "08:00", "22:00"))
        self.s.proposals = [Proposal(slot("Practice", 1), "source", a)]
        inspect(self.s)
        find_slots(self.s)
        self.assertEqual(self.s.rows[0].status, "conflict")
        self.assertEqual(self.s.rows[0].alternatives, [])

    def test_timeout_after_remote_write_is_reconciled(self):
        a = slot("Seminar")
        self.agenda(a)
        approve(self.s, lambda _: "all")
        insert = self.cal.insert

        def lost_response(key, event):
            insert(key, event)
            raise TimeoutError("simulated response loss")

        self.cal.insert = lost_response
        commit(self.s)
        self.assertEqual((self.s.receipts[0].status, self.s.receipts[0].event_id), ("verified", a.import_id))

    def test_independent_batch_rows_after_failure(self):
        a, b = slot("A"), slot("B", 1)
        self.agenda(a, b)
        approve(self.s, lambda _: "all")
        insert = self.cal.insert

        def intermittent(key, event):
            if key == a.import_id:
                raise TimeoutError("simulated write interruption")
            return insert(key, event)

        self.cal.insert = intermittent
        commit(self.s)
        self.assertEqual([r.status for r in self.s.receipts], ["unconfirmed", "created"])

    def test_preserved_id_after_move_and_reimport(self):
        old = slot("Practice", 2)
        event = self.cal.insert(old.import_id, old)
        self.cal.move(event.id, slot("Practice", 1), event.version)
        self.agenda(old)
        self.assertEqual(self.s.rows[0].status, "duplicate")
        self.assertIn("Tue", self.s.rows[0].detail)


class VisualValidationTests(unittest.TestCase):
    row = VisualRow(title="Lab", date_iso=None, weekday="Tuesday", start_time="18:00",
                    end_time="20:00", location=None, week_rule="all", evidence="Lab 18–20", uncertainty=None)

    def run_rows(self, *rows):
        return convert(VisualPage(rows=list(rows), warnings=[]), 2, MON, ZONE)

    def test_weekday_grid_and_even_week(self):
        items, notes = self.run_rows(self.row.model_copy(update={"week_rule": "even"}),
                                     self.row.model_copy(update={"week_rule": "odd"}))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].slot.start, wall(MON + timedelta(days=1), "18:00", ZONE))
        self.assertIn("outside", notes[0])
        self.assertIn("p2 row 1", items[0].evidence)

    def test_bad_or_uncertain_rows_are_held(self):
        items, notes = self.run_rows(self.row.model_copy(update={"start_time": None}),
                                     self.row.model_copy(update={"uncertainty": "Faint end time"}),
                                     self.row.model_copy(update={"date_iso": "2026-12-07"}),
                                     self.row.model_copy(update={"week_rule": "unclear"}),
                                     self.row.model_copy(update={"end_time": "08:00"}))
        self.assertEqual(items, [])
        self.assertEqual(len(notes), 5)

    def test_explicit_dates_override_reference_week(self):
        items, notes = self.run_rows(self.row.model_copy(update={"date_iso": "2027-02-02"}))
        self.assertFalse(notes)
        self.assertEqual(items[0].slot.start, wall(date(2027, 2, 2), "18:00", ZONE))

    def test_dst_gap_and_fold(self):
        for day in (date(2026, 3, 29), date(2026, 10, 25)):
            with self.subTest(day=day), self.assertRaises(ValueError):
                wall(day, "02:30", ZONE)
        self.assertEqual(wall(date(2026, 7, 6), "09:00", ZONE).hour, 7)
