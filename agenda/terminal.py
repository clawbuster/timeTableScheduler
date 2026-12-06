"""Render authoritative calendar values and gather a human selection outside the model."""
from .domain import Session, when
from .planning import reviewed_selection


def choose_event(events, zone, ask=input):
    print("\nSeveral occurrences match. Select the original event:")
    for i, item in enumerate(events, 1):
        print(f"  {i}. {item.slot.title} · {when(item.slot, zone)} · {item.slot.location}")
    while True:
        value = ask("Original event number [Enter to cancel]: ").strip()
        if not value:
            return None
        if value.isdigit() and 1 <= int(value) <= len(events):
            return events[int(value) - 1]
        print("Enter one listed number.")


def print_trace(s: Session, start=0):
    if s.trace[start:]:
        print("\nAgent activity")
        for line in s.trace[start:]:
            print(f"  {line}")


def show_review(s: Session):
    if s.clarification:
        print(f"\nClarification requested: {s.clarification}")
        return
    print(f"\nReview · {s.calendar.label} · {s.zone.key}")
    for note in s.notes:
        print(f"  Check: {note}")
    if not s.rows:
        print("  No eligible events.")
    for i, row in enumerate(s.rows, 1):
        p = row.proposal
        print(f"  {i}. [{row.status.upper()}] {p.slot.title} · {when(p.slot, s.zone)}"
              + (f" · {p.slot.location}" if p.slot.location else ""))
        print(f"     Source: {p.evidence}")
        if row.detail:
            print(f"     {'Overlaps' if row.status == 'conflict' else 'Details'}: {row.detail}")
        if row.status == "conflict":
            for j, option in enumerate(row.alternatives, 1):
                print(f"     Option {j}: {when(option, s.zone)}")
            if not row.alternatives:
                print("     No free slot fits 08:00–22:00. Retry with another date.")


def approve(s: Session, ask=input) -> bool:
    if not s.reviewed:
        return False
    move = next((r for r in s.rows if r.proposal.original), None)
    if move:
        p = move.proposal
        if move.status == "conflict" and move.alternatives:
            while True:
                ans = ask("Choose an option [Enter to cancel]: ").strip()
                if not ans:
                    return False
                if ans.isdigit() and 1 <= int(ans) <= len(move.alternatives):
                    p = p.at_slot(move.alternatives[int(ans) - 1])
                    break
                print("Enter one of the displayed option numbers.")
        elif move.status != "ready":
            return False
        print(f"\nMove {p.slot.title} on {s.calendar.label}\n"
              f"  From {when(p.original.slot, s.zone)}\n  To   {when(p.slot, s.zone)}")
        if ask("Apply this move? [y/N]: ").strip().casefold() not in {"y", "yes"}:
            return False
        s.approved = (p,)
        return True

    ready = {i: r.proposal for i, r in enumerate(s.rows, 1) if r.status == "ready"}
    has_options = any(row.alternatives for row in s.rows)
    if not ready and not has_options:
        return False
    if has_options:
        print("Use row.option to choose a suggested time, e.g. 2.1 for row 2, option 1.")
    while True:
        answer = ask(f"Create on {s.calendar.label}: type all for READY rows, or selected numbers "
                     "[Enter to cancel]: ").strip().lower()
        if not answer:
            return False
        try:
            if answer == "all":
                choices = [(i, 0) for i in ready]
            else:
                choices = []
                for item in dict.fromkeys(answer.split(",")):
                    index, dot, option = item.strip().partition(".")
                    choices.append((int(index), int(option) if dot else 0))
            s.approved = reviewed_selection(s, choices)
            return True
        except ValueError as exc:
            print(f"Check your selection. {exc}")


def show_receipts(s: Session):
    print("\nCalendar receipts")
    for r in s.receipts:
        print(f"  [{r.status.upper()}] {r.title} · {r.detail}")
        if r.event_id:
            print(f"    ID {r.event_id}")
        if r.link:
            print(f"    {r.link}")
