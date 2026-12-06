"""Local browser interface for reviewing, approving and checking calendar operations."""
from __future__ import annotations

import asyncio
import json
import secrets
import tempfile
import webbrowser
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from time import monotonic

import uvicorn
from PIL import Image, UnidentifiedImageError
from pypdfium2 import PdfiumError
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .calendars import SQLiteCalendar
from .domain import Event, Proposal, Session, Slot, iso_day, wall, week_window, when
from .evaluation import EXAMPLES, EXAMPLE_WEEK
from .planning import commit, error_text, find_slots, inspect, reviewed_selection
from .vision import MAX_BYTES, Draft, read_drafts
from .workflow import Workflow, live_model

STATIC = Path(__file__).with_name("static")
FORMATS = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}


def slot_data(slot, zone):
    start, end = slot.start.astimezone(zone), slot.end.astimezone(zone)
    return {"title": slot.title, "location": slot.location, "when": when(slot, zone),
            "start": start.isoformat(), "end": end.isoformat(), "day": start.date().isoformat(),
            "startTime": start.strftime("%H:%M"), "endTime": end.strftime("%H:%M")}


@dataclass
class Review:
    session: Session
    agent_review: bool
    opened: float


@dataclass(frozen=True)
class Removal:
    entries: tuple[Event, ...]
    opened: float


class BrowserPlanner:
    def __init__(self, calendar, zone, *, model_factory=live_model, demo=False):
        self.calendar, self.zone = calendar, zone
        self.model_factory, self.demo = model_factory, demo
        self.reviews: dict[str, Review] = {}
        self.removals: dict[str, Removal] = {}
        self.write_lock = asyncio.Lock()

    def monday(self, value):
        day = iso_day(value) if value else (EXAMPLE_WEEK if self.demo else datetime.now(self.zone).date())
        return day - timedelta(days=day.weekday())

    def week(self, value):
        monday = self.monday(value)
        events = [{**slot_data(e.slot, self.zone), "id": e.id, "version": e.version,
                   "allDay": e.all_day} for e in self.calendar.between(*week_window(monday, self.zone))]
        return {"week": monday.isoformat(), "calendar": self.calendar.label, "zone": self.zone.key,
                "demo": self.demo, "events": events}

    def _session(self, monday):
        return Session(self.calendar, self.zone, monday, lambda _: None, search_days=7)

    def _keep(self, s, *, agent_review):
        now = monotonic()
        self.reviews = {k: v for k, v in self.reviews.items() if now - v.opened < 1800}
        if len(self.reviews) >= 48:
            self.reviews.pop(next(iter(self.reviews)))
        key = secrets.token_urlsafe(24)
        self.reviews[key] = Review(s, agent_review, now)
        rows = []
        for i, row in enumerate(s.rows, 1):
            p = row.proposal
            rows.append({**slot_data(p.slot, self.zone), "row": i, "status": row.status,
                         "detail": row.detail, "evidence": p.evidence,
                         "original": when(p.original.slot, self.zone) if p.original else None,
                         "blockers": [slot_data(b, self.zone) for b in row.blockers],
                         "options": [slot_data(b, self.zone) for b in row.alternatives]})
        return {"review": key, "rows": rows, "notes": s.notes, "trace": s.trace}

    def focus_week(self, dates, fallback):
        weeks = Counter(self.monday(d) for d in dates if d)
        return weeks.most_common(1)[0][0] if weeks else fallback

    async def _availability(self, model, s):
        flow = Workflow(model)
        await flow.run(flow.availability, "Check availability for the proposed timetable.", s)
        return {**self._keep(s, agent_review=True), "week": s.monday.isoformat()}

    async def timetable(self, path, week):
        s = self._session(self.monday(week))
        if self.demo:
            uploaded = path.read_bytes()
            if not any(uploaded == (EXAMPLES / n).read_bytes() for n in ("timetable.png", "timetable.pdf")):
                raise ValueError("Offline demo accepts the bundled timetable.png or timetable.pdf. "
                                 "Start the GUI without --demo to read your own file.")
        async with self.model_factory() as model:
            try:
                drafts, notes = await read_drafts(path, s.monday, s.zone, model)
            except (UnidentifiedImageError, PdfiumError) as exc:
                raise ValueError("The timetable could not be opened. Try an unlocked PDF or a readable image.") from exc
            except Image.DecompressionBombError as exc:
                raise ValueError("Resize the image to 50 megapixels or smaller.") from exc
            s.monday = self.focus_week((d.date for d in drafts), s.monday)
            result = {"drafts": [asdict(d) for d in drafts], "notes": notes, "week": s.monday.isoformat()}
            if not drafts or any(d.estimated or d.issue for d in drafts):
                # Do not run availability or issue a write token for unverified times.
                return {**result, "needsCheck": True}
            s.proposals = [d.proposal(self.zone) for d in drafts]
            s.notes = notes + [f"{d.title} · {d.note}" for d in drafts if d.note]
            s.trace.append(f"Timetable reader · {len(drafts)} validated rows")
            return {**result, **await self._availability(model, s)}

    async def check_rows(self, data):
        """Check user-edited imports. This endpoint cannot move, delete or save anything."""
        rows = data.get("rows")
        if not isinstance(rows, list) or not rows:
            raise ValueError("Select at least one timetable event.")
        s = self._session(self.monday(None))
        for i, row in enumerate(rows, 1):
            if not isinstance(row, dict) or any(not isinstance(v, str) for v in row.values()):
                raise ValueError("Enter text values for the selected events.")
            draft = Draft(*(row.get(f, "") for f in ("title", "date", "start", "end", "location")),
                          evidence="Checked in editor · " + row.get("evidence", "Manual entry"))
            try:
                s.proposals.append(draft.proposal(s.zone))
            except ValueError as exc:
                raise ValueError(f"{draft.title or f'Selected row {i}'} · {exc}") from exc
        s.monday = self.focus_week((r["date"] for r in rows), s.monday)
        s.trace.append(f"Timetable editor · {len(rows)} confirmed rows")
        async with self.model_factory() as model:
            return await self._availability(model, s)

    def fresh_preview(self, data):
        """Snapshot the exact version of each candidate. No IDs come from the browser."""
        scope = data.get("scope")
        if scope not in ("week", "all"):
            raise ValueError("Choose the displayed week or all dates.")
        window = None
        if scope == "week":
            if not isinstance(data.get("week"), str) or not data["week"]:
                raise ValueError("Choose a week first.")
            window = week_window(self.monday(data["week"]), self.zone)
        entries = tuple(self.calendar.owned_entries(window))
        now = monotonic()
        self.removals = {k: v for k, v in self.removals.items() if now - v.opened < 600}
        if len(self.removals) >= 12:
            self.removals.pop(next(iter(self.removals)))
        key = secrets.token_urlsafe(24) if entries else ""
        if key:
            self.removals[key] = Removal(entries, now)
        return {"preview": key, "calendar": self.calendar.label, "entries": [
            {"title": e.slot.title, "when": when(e.slot, self.zone), "legacy": e.origin == "legacy"}
            for e in entries]}

    async def fresh_confirm(self, data):
        async with self.write_lock:
            key = data.get("preview")
            if not isinstance(key, str) or data.get("confirm") is not True:
                raise ValueError("Confirm the displayed deletion list first.")
            snapshot = self.removals.pop(key, None)
            if snapshot is None or monotonic() - snapshot.opened >= 600:
                raise HTTPException(409, "Preview expired or already used. Open Fresh start again.")
            results = []
            for e in snapshot.entries:
                detail = ""
                try:
                    status = self.calendar.delete_owned(e)
                except Exception as exc:
                    status, detail = "unconfirmed", error_text(exc)
                results.append({"title": e.slot.title, "when": when(e.slot, self.zone),
                                "status": status, "detail": detail})
            # Old reviews in other tabs must check availability again before writing.
            self.reviews.clear()
            self.removals.clear()
            return {"results": results}

    def manual(self, data):
        day = iso_day(data.get("date", ""))
        s = self._session(self.monday(day.isoformat()))
        original = None
        if data.get("eventId"):
            original = self.calendar.get(data["eventId"])
            if not original or original.version != data.get("version"):
                raise HTTPException(409, "This event changed. Refresh the week and select it again.")
            if original.all_day:
                raise ValueError("Choose a timed occurrence to reschedule.")
            title, location = original.slot.title, original.slot.location
        else:
            title, location = data.get("title", "").strip(), data.get("location", "").strip()
            if not title:
                raise ValueError("Enter an event title.")
        end_day = iso_day(data.get("endDate") or day.isoformat())
        slot = Slot(title, wall(day, data.get("start", ""), self.zone),
                    wall(end_day, data.get("end", ""), self.zone), location)
        s.proposals = [Proposal(slot, "Selected calendar event" if original else "Manual entry", original)]
        inspect(s)
        if s.needs_slots:
            find_slots(s)
        s.reviewed = True
        return self._keep(s, agent_review=False)

    async def apply(self, key, choices):
        # Serialise local approvals across tabs. The calendar gate re-reads each selected slot.
        async with self.write_lock:
            item = self.reviews.get(key)
            if item is None or monotonic() - item.opened >= 1800:
                raise HTTPException(409, "This review expired. Review the event or timetable again.")
            s = item.session
            picked = reviewed_selection(s, choices)
            if s.committed and picked != s.approved:
                raise HTTPException(409, "This review was already applied. Start a new review for other rows.")
            if not s.committed:
                s.approved = picked
                if item.agent_review:
                    async with self.model_factory() as model:
                        flow = Workflow(model)
                        await flow.run(flow.calendar, "Apply the selection approved in the browser.", s)
                else:
                    commit(s)
            if not s.committed:
                raise RuntimeError("The calendar did not return a result. Review again.")
            return {"receipts": [{**asdict(r), "day": p.slot.start.astimezone(self.zone).date().isoformat()}
                                 for r, p in zip(s.receipts, s.approved, strict=True)]}


async def read_body(request, limit):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            raise HTTPException(413, "File exceeds 24 MiB." if limit == MAX_BYTES else "Request is too large.")
        data.extend(chunk)
    return data


async def json_object(request):
    value = json.loads(await read_body(request, 128 * 1024))
    if not isinstance(value, dict):
        raise ValueError("A JSON object is required.")
    return value


def create_app(planner):
    async def index(request):
        return FileResponse(STATIC / "index.html")

    async def week(request):
        return JSONResponse(planner.week(request.query_params.get("week")))

    async def manual(request):
        data = await json_object(request)
        if any(not isinstance(value, str) for value in data.values()):
            raise ValueError("Enter text values for the event fields.")
        return JSONResponse(planner.manual(data))

    async def upload(request):
        week = request.query_params.get("week")
        if request.query_params.get("sample") == "1":
            return JSONResponse(await planner.timetable(EXAMPLES / "timetable.png", week))
        suffix = Path(request.query_params.get("name", "")).suffix.lower()
        if suffix not in FORMATS:
            raise ValueError("Choose a PDF, PNG, JPEG or WebP timetable.")
        data = await read_body(request, MAX_BYTES)
        if not data:
            raise ValueError("The selected file is empty.")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ("timetable" + suffix)
            path.write_bytes(data)
            return JSONResponse(await planner.timetable(path, week))

    async def check_rows(request):
        return JSONResponse(await planner.check_rows(await json_object(request)))

    async def fresh_preview(request):
        return JSONResponse(planner.fresh_preview(await json_object(request)))

    async def fresh_confirm(request):
        return JSONResponse(await planner.fresh_confirm(await json_object(request)))

    async def apply(request):
        data = await json_object(request)
        key, choices = data.get("review"), data.get("choices")
        if not isinstance(key, str) or not isinstance(choices, list) or not all(
            isinstance(pair, list) and len(pair) == 2 and all(type(i) is int for i in pair) for pair in choices
        ):
            raise ValueError("Choose events from a current review.")
        return JSONResponse(await planner.apply(key, choices))

    app = Starlette(routes=[Route("/", index), Mount("/assets", app=StaticFiles(directory=STATIC)),
                            Route("/api/week", week), Route("/api/manual", manual, methods=["POST"]),
                            Route("/api/timetable", upload, methods=["POST"]),
                            Route("/api/check-rows", check_rows, methods=["POST"]),
                            Route("/api/fresh-preview", fresh_preview, methods=["POST"]),
                            Route("/api/fresh-confirm", fresh_confirm, methods=["POST"]),
                            Route("/api/apply", apply, methods=["POST"])])

    async def local_requests(request, call_next):
        if request.method == "POST":
            origin = request.headers.get("origin")
            if request.headers.get("x-studentagenda") != "1" or (origin and origin != str(request.base_url).rstrip("/")):
                return JSONResponse({"error": "Open the planner at its local address."}, status_code=403)
        try:
            response = await call_next(request)
        except (ValueError, UnicodeError) as exc:
            response = JSONResponse({"error": str(exc)}, status_code=400)
        except Exception as exc:
            response = JSONResponse({"error": error_text(exc)}, status_code=502)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = ("default-src 'self'; object-src 'none'; "
                                                       "img-src 'self' data: blob:; frame-ancestors 'none'; base-uri 'none'")
        return response

    async def http_error(request, exc):
        return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)

    app.add_exception_handler(HTTPException, http_error)
    app.add_middleware(BaseHTTPMiddleware, dispatch=local_requests)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    return app


async def serve_gui(args, zone, calendar_for):
    if not 1 <= args.port <= 65535:
        raise ValueError("Choose a port between 1 and 65535.")
    if args.demo:
        from .replay import replay_model
        calendar = SQLiteCalendar()
        planner = BrowserPlanner(calendar, zone, model_factory=replay_model, demo=True)
    else:
        calendar = calendar_for(zone)
        planner = BrowserPlanner(calendar, zone)
    url = f"http://127.0.0.1:{args.port}"
    server = uvicorn.Server(uvicorn.Config(create_app(planner), host="127.0.0.1", port=args.port,
                                           log_level="warning", access_log=False, proxy_headers=False))

    async def open_when_ready():
        while not server.started and not server.should_exit:
            await asyncio.sleep(.1)
        if server.started:
            await asyncio.to_thread(webbrowser.open, url)

    opener = None if args.no_browser else asyncio.create_task(open_when_ready())
    print(f"StudentAgenda is at {url} · {calendar.label}. Press Ctrl+C to stop.", flush=True)
    try:
        await server.serve()
    finally:
        if opener:
            opener.cancel()
        if isinstance(calendar, SQLiteCalendar):
            calendar.close()
    return 0
