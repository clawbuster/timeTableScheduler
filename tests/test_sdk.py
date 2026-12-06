import io
import unittest
from contextlib import redirect_stdout

from agenda.evaluation import evaluate
from agenda.replay import replay_model
from agenda.workflow import configure_sdk
from main import demo


class SDKIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        configure_sdk()

    async def test_complete_replay_uses_real_sdk_handoffs(self):
        output = io.StringIO()
        with redirect_stdout(output):
            code = await demo()
        self.assertEqual(code, 0)
        transcript = output.getvalue()
        for evidence in ["Change agent → Availability agent", "Availability agent → Resolution agent",
                         "Resolution agent → Calendar agent", "Availability agent → Calendar agent",
                         "Calendar agent · calendar_action()", "[MOVED]", "[DUPLICATE]", "Industrial AI Lab"]:
            self.assertIn(evidence, transcript)

    async def test_two_visual_formats_and_metric_pipeline(self):
        async with replay_model() as model:
            with redirect_stdout(io.StringIO()):
                self.assertTrue(await evaluate(model))

    async def test_clarification_preserves_request_and_accepts_reply(self):
        from unittest.mock import patch
        from zoneinfo import ZoneInfo

        from agenda.calendars import SQLiteCalendar
        from agenda.domain import Session, Slot, wall
        from agenda.evaluation import EXAMPLE_WEEK
        from agenda.replay import ReplayTransport, SAMPLE_REQUEST
        from agenda.workflow import Workflow
        from main import demo_answers, review_and_apply
        from datetime import date

        original_call = ReplayTransport.move_call
        seen = []

        def clarify_or_stage(transport, text):
            seen.append(text)
            if len(seen) == 1:
                return "ask_for_details", {"question": "Which day should the practice move to?"}
            return original_call(transport, SAMPLE_REQUEST)

        zone = ZoneInfo("Europe/Brussels")
        cal = SQLiteCalendar()
        self.addCleanup(cal.close)
        original = Slot("Soccer practice", wall(date(2026, 12, 9), "18:30", zone),
                        wall(date(2026, 12, 9), "19:30", zone))
        cal.insert("soccer", original)
        s = Session(cal, zone, EXAMPLE_WEEK, lambda _: None)
        with patch.object(ReplayTransport, "move_call", clarify_or_stage):
            async with replay_model() as model:
                flow = Workflow(model)
                with redirect_stdout(io.StringIO()):
                    await review_and_apply(flow, s, flow.change, "Move soccer practice from Wednesday.",
                                           ask=demo_answers("Tuesday", "yes"))
        self.assertIn("Move soccer practice from Wednesday.", seen[1])
        self.assertIn("Student reply: Tuesday", seen[1])
        self.assertEqual(s.receipts[0].status, "moved")
        self.assertEqual(cal.get("soccer").slot.start, wall(date(2026, 12, 8), "18:30", zone))
