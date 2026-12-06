"""Deterministic decisions shared by agent tools, the preview and the write gate."""
from __future__ import annotations

from datetime import timedelta

from .calendars import Occupied
from .domain import (
    ExistingID, MoveRequest, Proposal, Receipt, ReviewRow, Session, Slot, StaleEvent,
    iso_day, wall, week_window, when, words,
)


def prepare_move(s: Session, req: MoveRequest):
    """Use calendar results as the only source of IDs. A person resolves ties."""
    tokens = set(words(req.title_query).split())
    if not tokens:
        raise ValueError("Please supply an event title.")
    if req.source_date:
        source = iso_day(req.source_date)
        start, end = wall(source, "00:00", s.zone), wall(source + timedelta(days=1), "00:00", s.zone)
    else:
        start, end = week_window(s.monday, s.zone)
    matches = [e for e in s.calendar.between(start, end)
               if start <= e.slot.start < end and tokens <= set(words(e.slot.title).split())]
    if not matches:
        s.notes.append(f"No event matched “{req.title_query}” in the source date range. "
                       "Use list and retry with the event title and original date.")
        return
    original = matches[0] if len(matches) == 1 else s.choose_event(matches)
    if original is None:
        s.notes.append("Several events matched. Choose one original occurrence to continue.")
        return
    if original.all_day:
        s.notes.append("This is an all-day event. Choose a timed occurrence to reschedule.")
        return
    if not any((req.target_date, req.target_start, req.target_end)):
        raise ValueError("Supply a new date, start time or end time.")
    target = iso_day(req.target_date) if req.target_date else original.slot.start.astimezone(s.zone).date()
    old_clock = original.slot.start.astimezone(s.zone).strftime("%H:%M")
    start = wall(target, req.target_start or old_clock, s.zone)
    end = wall(target, req.target_end, s.zone) if req.target_end else start + (original.slot.end - original.slot.start)
    proposed = Slot(original.slot.title, start, end, original.slot.location)
    s.proposals = [Proposal(proposed, f"original {when(original.slot, s.zone)}", original)]


def classify(s: Session, p: Proposal, held: list[Proposal]) -> ReviewRow:
    existing = s.calendar.get(p.id) if p.original else s.calendar.imported(p.id)
    if p.original:
        if existing and existing.slot.same_occurrence(p.slot):
            return ReviewRow(p, "unchanged", "Already at the requested time.")
        if not existing or existing.version != p.original.version:
            return ReviewRow(p, "stale", "The original was edited or removed. Run the request again.")
    elif existing:
        return ReviewRow(p, "duplicate", f"Previously imported; currently {when(existing.slot, s.zone)}.")

    nearby = s.calendar.between(p.slot.start, p.slot.end)
    if not p.original:
        if any(e.slot.same_occurrence(p.slot) for e in nearby):
            return ReviewRow(p, "duplicate", "A matching title and interval already exist on the calendar.")
    blockers = [e.slot for e in nearby if e.id != p.id and e.busy and e.slot.overlaps(p.slot)]
    blockers.extend(other.slot for other in held if other.slot.overlaps(p.slot))
    if blockers:
        detail = " | ".join(f"{b.title} ({when(b, s.zone)})" for b in blockers)
        return ReviewRow(p, "conflict", detail, blockers=blockers)
    return ReviewRow(p, "ready")


def inspect(s: Session):
    held: list[Proposal] = []
    rows = []
    seen = set()
    for proposal in s.proposals:
        if not proposal.original and proposal.id in seen:
            row = ReviewRow(proposal, "duplicate", "The same occurrence appeared earlier in this input.")
        else:
            row = classify(s, proposal, held)
        seen.add(proposal.id)
        rows.append(row)
        if row.status == "ready":
            held.append(proposal)
    s.rows, s.inspected = rows, True


def find_slots(s: Session):
    """Find duration-preserving options, reusing calendar reads across the batch."""
    if not s.inspected:
        raise ValueError("Check the calendar before looking for alternatives.")
    ready = [r.proposal.slot for r in s.rows if r.status == "ready"]
    cache = {}
    recommended = []
    for row in s.rows:
        if row.status != "conflict":
            continue
        p = row.proposal
        requested_day = p.slot.start.astimezone(s.zone).date()
        duration = p.slot.end - p.slot.start
        row.alternatives = []
        for offset in range(s.search_days):
            day = requested_day + timedelta(days=offset)
            opens, closes = wall(day, "08:00", s.zone), wall(day, "22:00", s.zone)
            if duration > closes - opens:
                continue
            if day not in cache:
                cache[day] = s.calendar.between(opens, closes)
            busy = ready + [e.slot for e in cache[day] if e.busy and e.id != p.id]
            free = []
            start = opens
            while start + duration <= closes:
                candidate = p.slot.at(start)
                keeps_original = p.original is not None and candidate.same_occurrence(p.original.slot)
                if not keeps_original and not any(candidate.overlaps(item) for item in busy):
                    free.append(candidate)
                start += timedelta(minutes=15)
            if free:
                # Give separate rows distinct first choices when space permits.
                free.sort(key=lambda slot: (any(slot.overlaps(r) for r in recommended),
                                            abs(slot.start - p.slot.start), slot.start < p.slot.start))
                row.alternatives = free[:3]
                recommended.append(free[0])
                break
    s.searched = True


def reviewed_selection(s: Session, choices: list[tuple[int, int]]) -> tuple[Proposal, ...]:
    """Resolve one-based row/option numbers against what this person was shown (0 = original time)."""
    if not s.reviewed or not choices:
        raise ValueError("Select at least one reviewed event.")
    selected, seen = [], set()
    for index, option in choices:
        if index in seen or not 1 <= index <= len(s.rows):
            raise ValueError("Choose each displayed event at most once.")
        seen.add(index)
        row = s.rows[index - 1]
        if option == 0 and row.status == "ready":
            proposal = row.proposal
        elif row.status == "conflict" and 1 <= option <= len(row.alternatives):
            proposal = row.proposal.at_slot(row.alternatives[option - 1])
        else:
            raise ValueError("Choose a displayed available time or skip that event.")
        for other in selected:
            if other.slot.overlaps(proposal.slot):
                raise ValueError(f'“{proposal.slot.title}” overlaps your selection for “{other.slot.title}”. '
                                 'Choose different times or skip one event.')
        selected.append(proposal)
    return tuple(selected)


def error_text(exc: Exception) -> str:
    from googleapiclient.errors import HttpError
    from openai import APIStatusError, APIConnectionError
    if isinstance(exc, HttpError):
        return f"Google Calendar HTTP {exc.resp.status}: {exc.reason}"
    if isinstance(exc, APIStatusError):
        return f"Model HTTP {exc.status_code} ({exc.code or 'API error'}). Check provider, credentials, deployment and quota."
    if isinstance(exc, APIConnectionError):
        return "Could not reach the configured model endpoint. Check the endpoint and connection."
    return str(exc) or type(exc).__name__


def commit(s: Session):
    if not s.reviewed or not s.approved or s.committed:
        raise ValueError("A fresh reviewed selection is required.")
    s.committed = True
    for p in s.approved:
        try:
            checked = classify(s, p, [])
        except Exception as exc:
            s.receipts.append(Receipt("read failed", p.slot.title, error_text(exc)))
            continue
        if checked.status != "ready":
            s.receipts.append(Receipt(checked.status, p.slot.title, checked.detail))
            continue
        try:
            if p.original:
                event = s.calendar.move(p.id, p.slot, p.original.version)
                verb = "moved"
            else:
                event = s.calendar.insert(p.id, p.slot)
                verb = "created"
            s.receipts.append(Receipt(verb, event.slot.title, when(event.slot, s.zone), event.id, event.link))
        except (ExistingID, StaleEvent, Occupied) as exc:
            detail = "The original import ID already exists." if isinstance(exc, ExistingID) else str(exc)
            s.receipts.append(Receipt("skipped", p.slot.title, detail))
        except Exception as exc:
            # A response can be lost after the service accepts a mutation.
            try:
                observed = s.calendar.get(p.id) if p.original else s.calendar.imported(p.id)
            except Exception:
                observed = None
            if observed and observed.slot.same_occurrence(p.slot):
                s.receipts.append(Receipt("verified", observed.slot.title, when(observed.slot, s.zone),
                                          observed.id, observed.link))
            else:
                s.receipts.append(Receipt("unconfirmed", p.slot.title,
                                          error_text(exc) + " Inspect the calendar before retrying."))
