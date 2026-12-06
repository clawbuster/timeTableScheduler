"""Calendar types and time arithmetic. Instants are stored and compared in UTC."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, timezone
from typing import Callable, Literal, Protocol
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from pydantic import BaseModel

UTC = timezone.utc
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def words(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


def iso_day(text: str) -> date:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise ValueError("Use YYYY-MM-DD for the date.")
    return date.fromisoformat(text)


def wall(day: date, clock: str, zone: ZoneInfo) -> datetime:
    """Resolve a local HH:MM; a skipped or repeated DST hour needs clarification."""
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", clock):
        raise ValueError("Use an explicit 24-hour time, HH:MM.")
    naive = datetime.combine(day, time.fromisoformat(clock))
    candidates = {naive.replace(tzinfo=zone, fold=f).astimezone(UTC) for f in (0, 1)}
    valid = [t for t in candidates if t.astimezone(zone).replace(tzinfo=None) == naive]
    if len(valid) != 1:
        raise ValueError(f"{day} {clock} is ambiguous or missing at a clock change.")
    return valid[0]


def week_window(monday: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    return wall(monday, "00:00", zone), wall(monday + timedelta(days=7), "00:00", zone)


@dataclass(frozen=True)
class Slot:
    title: str
    start: datetime
    end: datetime
    location: str = ""

    def __post_init__(self):
        if not self.title.strip() or self.start.utcoffset() is None or self.end.utcoffset() is None:
            raise ValueError("A title and timezone-aware endpoints are required.")
        object.__setattr__(self, "start", self.start.astimezone(UTC))
        object.__setattr__(self, "end", self.end.astimezone(UTC))
        if self.end <= self.start:
            raise ValueError("End must follow start.")

    def overlaps(self, other: Slot) -> bool:
        return self.start < other.end and other.start < self.end

    def at(self, start: datetime) -> Slot:
        return replace(self, start=start, end=start + (self.end - self.start))

    def same_occurrence(self, other: Slot) -> bool:
        return (words(self.title), self.start, self.end) == (words(other.title), other.start, other.end)

    @property
    def import_id(self) -> str:
        original = f"student-agenda/v1/{words(self.title)}/{self.start.isoformat()}/{self.end.isoformat()}"
        return uuid5(NAMESPACE_URL, original).hex


def when(slot: Slot, zone: ZoneInfo) -> str:
    start, end = slot.start.astimezone(zone), slot.end.astimezone(zone)
    fmt = "%H:%M" if start.date() == end.date() else "%a %d %b %Y %H:%M"
    return f"{start:%a %d %b %Y %H:%M}–{end.strftime(fmt)}"


@dataclass(frozen=True)
class Event:
    id: str
    slot: Slot
    version: str
    busy: bool = True
    all_day: bool = False
    link: str = ""
    origin: Literal["marked", "legacy", ""] = ""


class Calendar(Protocol):
    label: str

    def get(self, event_id: str) -> Event | None: ...
    def imported(self, source_key: str) -> Event | None: ...
    def owned_entries(self, window: tuple[datetime, datetime] | None) -> list[Event]: ...
    def delete_owned(self, expected: Event) -> str: ...
    def between(self, start: datetime, end: datetime) -> list[Event]: ...
    def insert(self, event_id: str, slot: Slot) -> Event: ...
    def move(self, event_id: str, slot: Slot, version: str) -> Event: ...


class StaleEvent(Exception):
    """The reviewed event was edited elsewhere."""


class ExistingID(Exception):
    """An insert collided with an existing event ID."""


class VisualRow(BaseModel):
    title: str
    date_iso: str | None
    weekday: str | None
    start_time: str | None
    end_time: str | None
    location: str | None
    week_rule: Literal["all", "odd", "even", "unclear"]
    evidence: str
    uncertainty: str | None
    time_basis: Literal["printed", "grid", "unclear"] | None = None
    annotation: str | None = None


class VisualPage(BaseModel):
    rows: list[VisualRow]
    warnings: list[str]
    first_date_iso: str | None = None


class MoveRequest(BaseModel):
    title_query: str
    source_date: str | None
    target_date: str | None
    target_start: str | None
    target_end: str | None


@dataclass(frozen=True)
class Proposal:
    slot: Slot
    evidence: str
    original: Event | None = None
    source_id: str | None = None

    def at_slot(self, slot: Slot) -> Proposal:
        return replace(self, slot=slot, source_id=self.id)

    @property
    def id(self) -> str:
        return self.original.id if self.original else (self.source_id or self.slot.import_id)


@dataclass
class ReviewRow:
    proposal: Proposal
    status: Literal["ready", "duplicate", "conflict", "stale", "unchanged"]
    detail: str = ""
    alternatives: list[Slot] = field(default_factory=list)
    blockers: list[Slot] = field(default_factory=list)


@dataclass(frozen=True)
class Receipt:
    status: str
    title: str
    detail: str
    event_id: str = ""
    link: str = ""


@dataclass
class Session:
    calendar: Calendar
    zone: ZoneInfo
    monday: date
    choose_event: Callable[[list[Event]], Event | None]
    proposals: list[Proposal] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    rows: list[ReviewRow] = field(default_factory=list)
    inspected: bool = False
    searched: bool = False
    reviewed: bool = False
    approved: tuple[Proposal, ...] = ()
    committed: bool = False
    receipts: list[Receipt] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)
    clarification: str | None = None
    search_days: int = 1

    @property
    def needs_slots(self) -> bool:
        return any(r.status == "conflict" for r in self.rows)
