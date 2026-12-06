"""Compare live visual extraction with the independently labelled sample rows."""
from collections import Counter
from datetime import date
import json
from zoneinfo import ZoneInfo

from .calendars import ROOT
from .domain import words
from .vision import extract

EXAMPLES = ROOT / "examples"
EXAMPLE_WEEK = date(2026, 12, 7)


async def evaluate(model):
    zone = ZoneInfo("Europe/Brussels")
    labels = json.loads((EXAMPLES / "expected.json").read_text(encoding="utf-8"))
    expected = [(words(r["title"]), r["date_iso"], r["start_time"], r["end_time"], words(r["location"]))
                for r in labels]
    perfect = True
    for name in ("timetable.png", "timetable.pdf"):
        proposals, notes = await extract(EXAMPLES / name, EXAMPLE_WEEK, zone, model)
        observed = []
        for p in proposals:
            t, u = p.slot.start.astimezone(zone), p.slot.end.astimezone(zone)
            observed.append((words(p.slot.title), t.date().isoformat(), t.strftime("%H:%M"),
                             u.strftime("%H:%M"), words(p.slot.location)))
        gold, got = Counter(expected), Counter(observed)
        gold_times = Counter(r[:4] for r in expected)
        got_times = Counter(r[:4] for r in observed)
        tp = sum((gold_times & got_times).values())
        precision = tp / len(observed) if observed else 0.0
        recall = tp / len(expected)
        full = sum((gold & got).values())
        print(f"\n{name}: {tp}/{len(expected)} event intervals matched; "
              f"precision {precision:.1%}, recall {recall:.1%}; {full}/{len(expected)} also matched room.")
        for label, diff in (("Missed or different", gold - got), ("Extra or different", got - gold)):
            for item, count in diff.items():
                print(f"  {label} ({count}): {' | '.join(item)}")
        for note in notes:
            print(f"  Check: {note}")
        perfect &= got == gold
    return perfect
