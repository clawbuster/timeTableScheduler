"""Command-line entry point for the element61 student agenda prototype."""
import argparse
import asyncio
import os
import sys
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

from agenda.calendars import GoogleCalendar, ROOT, SQLiteCalendar
from agenda.domain import Session, iso_day, week_window, when
from agenda.evaluation import EXAMPLES, EXAMPLE_WEEK, evaluate
from agenda.planning import error_text
from agenda.terminal import approve, choose_event, print_trace, show_receipts, show_review
from agenda.vision import extract
from agenda.workflow import Workflow, configure_sdk, live_model


def parser():
    p = argparse.ArgumentParser(description="Import a timetable or reschedule one calendar occurrence.")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("demo", help="Run a credential-free SDK replay against a temporary SQLite calendar.")
    gui = sub.add_parser("gui", help="Open the local browser planner for uploads and manual events.")
    gui.add_argument("--port", type=int, default=8765, help="Local HTTP port (default 8765).")
    gui.add_argument("--no-browser", action="store_true", help="Print the URL without opening a browser.")
    gui.add_argument("--demo", action="store_true", help="Use the sample timetable and a temporary local calendar.")
    sub.add_parser("evaluate", help="Measure live vision on the two labelled example files.")
    for name in ("import", "change", "list"):
        s = sub.add_parser(name)
        s.add_argument("--week", metavar="YYYY-MM-DD", help="Reference Monday (default: current local week).")
        if name == "import":
            s.add_argument("file", type=Path, help="PDF, PNG, JPEG, or WebP timetable.")
        if name == "change":
            s.add_argument("request", help="One plain-language rescheduling request.")
        if name != "list":
            s.add_argument("--preview", action="store_true", help="Print the review and stop before approval.")
    return p


def calendar_for(zone):
    kind = os.getenv("CALENDAR_BACKEND", "google").strip().lower()
    if kind == "google":
        return GoogleCalendar.connect(zone)
    if kind == "sqlite":
        return SQLiteCalendar(ROOT / ".state" / "agenda.sqlite3")
    raise ValueError("CALENDAR_BACKEND must be google or sqlite.")


def list_week(cal, monday, zone):
    events = cal.between(*week_window(monday, zone))
    print(f"\nWeek of {monday} · {cal.label} · {zone.key}")
    for e in events:
        annotation = " [all day]" if e.all_day else ""
        print(f"  {e.slot.title}{annotation} · {when(e.slot, zone)} · {e.slot.location or '—'} · ID {e.id}")
    if not events:
        print("  No events.")
    return events


async def review_and_apply(flow, s, agent, message, *, preview=False, ask=input):
    await flow.run(agent, message, s)
    while agent is flow.change and s.clarification and not preview:
        print(f"\n{s.clarification}")
        answer = ask("Your clarification [Enter to cancel]: ").strip()
        if not answer:
            print("Calendar writes: 0.")
            return 0
        message = f"{message}\nAssistant clarification: {s.clarification}\nStudent reply: {answer}"
        s.clarification = None
        await flow.run(agent, message, s)
    print_trace(s)
    show_review(s)
    if preview:
        print("\nPreview finished. Calendar writes: 0.")
        return 0
    if not approve(s, ask):
        print("\nCalendar writes: 0.")
        return 0
    before = len(s.trace)
    await flow.run(flow.calendar, "Apply the selection approved in the terminal.", s)
    if not s.committed:
        raise RuntimeError("The calendar tool did not run.")
    print_trace(s, before)
    show_receipts(s)
    return int(any(r.status in {"read failed", "unconfirmed", "stale", "skipped", "conflict"} for r in s.receipts))


async def import_file(model, s, path):
    s.proposals, s.notes = await extract(path, s.monday, s.zone, model)
    s.trace.append(f"Timetable reader · {len(s.proposals)} validated row(s) from {path.name}")


def demo_answers(*answers):
    replies = iter(answers)

    def respond(prompt):
        reply = next(replies)
        print(f"{prompt}{reply} [scripted demo choice]")
        return reply
    return respond


async def demo():
    from agenda.replay import SAMPLE_REQUEST, replay_model
    zone = ZoneInfo("Europe/Brussels")
    print("OFFLINE REPLAY · fixed model replies, real SDK handoffs, temporary SQLite calendar.\n"
          "Run evaluate and import with your own credentials for live vision and Google evidence.")
    async with replay_model() as model:
        with closing(SQLiteCalendar()) as cal:
            def session():
                return Session(cal, zone, EXAMPLE_WEEK, lambda _: None)

            flow = Workflow(model)
            first = session()
            await import_file(model, first, EXAMPLES / "timetable.pdf")
            await review_and_apply(flow, first, flow.availability, "Review this timetable.", ask=demo_answers("all"))
            if len(first.receipts) != 5 or any(r.status != "created" for r in first.receipts):
                raise RuntimeError("The example should create five events.")
            original_id = next(r.event_id for r in first.receipts if r.title == "Soccer practice")

            move = session()
            print(f"\nStudent: {SAMPLE_REQUEST}")
            await review_and_apply(flow, move, flow.change, SAMPLE_REQUEST, ask=demo_answers("1", "yes"))
            if len(move.receipts) != 1 or move.receipts[0].event_id != original_id:
                raise RuntimeError("The example should move the original soccer event.")
            moved = cal.get(original_id).slot.start.astimezone(zone)
            if moved.strftime("%Y-%m-%d %H:%M") != "2026-12-08 20:00":
                raise RuntimeError("The example should choose the nearest later free start.")

            repeat = session()
            await import_file(model, repeat, EXAMPLES / "timetable.png")
            await review_and_apply(flow, repeat, flow.availability, "Review the same schedule again.", preview=True)
            if len(repeat.rows) != 5 or any(r.status != "duplicate" for r in repeat.rows):
                raise RuntimeError("Re-import should recognise every original occurrence.")
            if len(list_week(cal, EXAMPLE_WEEK, zone)) != 5:
                raise RuntimeError("Unexpected final calendar count.")
    print("\nPASS · five events, a named conflict, a same-ID move, and five duplicates recognised.")
    return 0


async def run(args):
    configure_sdk()
    if args.command == "demo":
        return await demo()
    if args.command == "evaluate":
        async with live_model() as model:
            return 0 if await evaluate(model) else 1
    zone = ZoneInfo(os.getenv("TIMEZONE", "").strip() or "Europe/Brussels")
    if args.command == "gui":
        from agenda.web import serve_gui
        return await serve_gui(args, zone, calendar_for)
    today = datetime.now(zone).date()
    monday = iso_day(args.week) if args.week else today - timedelta(days=today.weekday())
    if monday.weekday() != 0:
        raise ValueError("--week must be the Monday of the reference week.")
    print(f"Reference week: {monday} to {monday + timedelta(days=6)} · {zone.key}")
    if args.command == "list":
        cal = calendar_for(zone)
        try:
            list_week(cal, monday, zone)
        finally:
            if isinstance(cal, SQLiteCalendar):
                cal.close()
        return 0
    async with live_model() as model:
        cal = calendar_for(zone)
        try:
            def select_match(events):
                if args.preview:
                    for e in events:
                        print(f"  Possible source: {e.slot.title} · {when(e.slot, zone)}")
                    return None
                return choose_event(events, zone)

            s, flow = Session(cal, zone, monday, select_match), Workflow(model)
            if args.command == "import":
                await import_file(model, s, args.file)
                return await review_and_apply(flow, s, flow.availability, "Check the imported timetable.",
                                              preview=args.preview)
            return await review_and_apply(flow, s, flow.change, args.request, preview=args.preview)
        finally:
            if isinstance(cal, SQLiteCalendar):
                cal.close()


def main():
    load_dotenv(ROOT / ".env", override=False)
    try:
        return asyncio.run(run(parser().parse_args()))
    except (EOFError, KeyboardInterrupt):
        print("\nStopped. Use list to inspect any completed writes.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"Error: {error_text(exc)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    # Windows consoles and redirected logs must preserve timetable titles and arrows.
    for output in (sys.stdout, sys.stderr):
        if hasattr(output, "reconfigure"):
            output.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
