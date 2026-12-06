"""Interchangeable Google Calendar v3 and SQLite backends."""
from __future__ import annotations

import os
import re
import sqlite3
import tempfile
from datetime import datetime, time
from pathlib import Path
from time import time_ns
from uuid import uuid4
from zoneinfo import ZoneInfo

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from .domain import UTC, Event, ExistingID, Slot, StaleEvent

ROOT = Path(__file__).resolve().parents[1]
SCOPE = "https://www.googleapis.com/auth/calendar.events"


# Store the original import key even if conflict resolution changes the time.
SOURCE = "studentAgendaSourceV1"
RECORD = "studentAgendaRecordV1"
IMPORT_KEY = re.compile(r"[0-9a-f]{12}5[0-9a-f]{3}[89ab][0-9a-f]{15}")


def origin(key, slot, private):
    """Only a matching app marker or an exact pre-marker import key counts."""
    if SOURCE in private or RECORD in private:
        if (private.get(RECORD) == key and IMPORT_KEY.fullmatch(private.get(SOURCE, ""))
                and re.fullmatch(r"[0-9a-f]{32}", key)):
            return "marked"
        return ""
    return "legacy" if key == slot.import_id else ""


def deletion_check(expected, current):
    if not current:
        return "already absent"
    if not expected.origin or not current.origin or not current.version:
        return "protected"
    if current.version != expected.version or current.slot != expected.slot:
        return "changed"
    return ""


class Occupied(Exception):
    """Another event occupies the requested interval."""


class SQLiteCalendar:
    def __init__(self, path: str | Path = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.label = "SQLite demo" if path == ":memory:" else f"SQLite · {Path(path).name}"
        self.db = sqlite3.connect(path, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE IF NOT EXISTS events (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, start TEXT NOT NULL,
            end TEXT NOT NULL, location TEXT NOT NULL, version INTEGER NOT NULL,
            source_key TEXT)""")
        if "source_key" not in {r["name"] for r in self.db.execute("PRAGMA table_info(events)")}:
            self.db.execute("ALTER TABLE events ADD COLUMN source_key TEXT")

    def close(self):
        self.db.close()

    @staticmethod
    def _read(row):
        slot = Slot(row["title"], datetime.fromisoformat(row["start"]),
                    datetime.fromisoformat(row["end"]), row["location"])
        private = {SOURCE: row["source_key"], RECORD: row["id"]} if row["source_key"] else {}
        return Event(row["id"], slot, str(row["version"]), origin=origin(row["id"], slot, private))

    def get(self, event_id: str):
        row = self.db.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        return self._read(row) if row else None

    def imported(self, source_key):
        return self.get(source_key)

    def owned_entries(self, window):
        rows = (self.between(*window) if window else
                map(self._read, self.db.execute("SELECT * FROM events ORDER BY start,id")))
        return [e for e in rows if e.origin and (not window or window[0] <= e.slot.start < window[1])]

    def delete_owned(self, expected):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            reason = deletion_check(expected, self.get(expected.id))
            if reason:
                return reason
            removed = self.db.execute("DELETE FROM events WHERE id=? AND version=?",
                                      (expected.id, expected.version))
            return "deleted" if removed.rowcount else "changed"

    def between(self, start: datetime, end: datetime):
        rows = self.db.execute("SELECT * FROM events WHERE start < ? AND end > ? ORDER BY start,id",
                               (end.astimezone(UTC).isoformat(), start.astimezone(UTC).isoformat()))
        return [self._read(r) for r in rows]

    def _check_free(self, slot: Slot, ignore: str):
        if any(e.busy and e.id != ignore for e in self.between(slot.start, slot.end)):
            raise Occupied("A booking appeared during the write.")

    def insert(self, event_id: str, slot: Slot):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if self.get(event_id):
                raise ExistingID(event_id)
            self._check_free(slot, event_id)
            self.db.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?)", (
                event_id, slot.title, slot.start.isoformat(), slot.end.isoformat(), slot.location,
                time_ns(), event_id if IMPORT_KEY.fullmatch(event_id) else None))
            return self.get(event_id)

    def move(self, event_id: str, slot: Slot, version: str):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._check_free(slot, event_id)
            changed = self.db.execute(
                "UPDATE events SET start=?,end=?,version=version+1 WHERE id=? AND version=?",
                (slot.start.isoformat(), slot.end.isoformat(), event_id, version))
            if changed.rowcount != 1:
                raise StaleEvent("The event changed after review.")
            return self.get(event_id)


def credentials():
    token = ROOT / ".state" / "google-token.json"
    creds = Credentials.from_authorized_user_file(str(token), [SCOPE]) if token.exists() else None
    if creds and creds.valid:
        return creds
    if creds and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:
            creds = None
    if not creds or not creds.valid:
        file_name = os.getenv("GOOGLE_OAUTH_FILE", "").strip()
        if file_name:
            path = ROOT / file_name
            if not path.is_file():
                raise ValueError("GOOGLE_OAUTH_FILE must point to the downloaded Desktop app JSON.")
            flow = InstalledAppFlow.from_client_secrets_file(str(path), [SCOPE])
        else:
            client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
            secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
            if not client_id or not secret:
                raise ValueError("Set GOOGLE_OAUTH_FILE or both Google Desktop client fields in .env.")
            flow = InstalledAppFlow.from_client_config({"installed": {
                "client_id": client_id, "client_secret": secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": ["http://localhost"],
            }}, [SCOPE])
        creds = flow.run_local_server(port=0, prompt="consent")
    token.parent.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=token.parent, delete=False, encoding="utf-8") as temp:
        temp.write(creds.to_json())
    os.replace(temp.name, token)
    return creds


class GoogleCalendar:
    def __init__(self, service, calendar_id: str, zone: ZoneInfo):
        self.events = service.events()
        self.id, self.zone = calendar_id, zone
        self.label = f"Google Calendar · {calendar_id}"

    @classmethod
    def connect(cls, zone: ZoneInfo):
        service = build("calendar", "v3", credentials=credentials(), cache_discovery=False)
        return cls(service, os.getenv("GOOGLE_CALENDAR_ID", "").strip() or "primary", zone)

    @staticmethod
    def _standalone(item):
        # Never bulk-remove invitations, recurrence rules, exceptions, or all-day events.
        return (item.get("status") != "cancelled" and item.get("eventType", "default") == "default"
                and item.get("etag") and not item.get("recurringEventId") and not item.get("recurrence")
                and not item.get("attendees") and not item.get("attendeesOmitted")
                and item.get("organizer", {}).get("self") is not False
                and item.get("start", {}).get("dateTime") and item.get("end", {}).get("dateTime"))

    def _event(self, item: dict, calendar_zone: ZoneInfo) -> Event | None:
        if item.get("status") == "cancelled":
            return None

        def stamp(field):
            if field.get("dateTime"):
                dt = datetime.fromisoformat(field["dateTime"].replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=ZoneInfo(field.get("timeZone") or calendar_zone.key))
                return dt
            day = datetime.fromisoformat(field["date"]).date()
            return datetime.combine(day, time.min, tzinfo=calendar_zone)

        declined = any(a.get("self") and a.get("responseStatus") == "declined"
                       for a in item.get("attendees", []))
        slot = Slot(item.get("summary") or "(busy)", stamp(item["start"]), stamp(item["end"]),
                    item.get("location", ""))
        owned = ""
        if self._standalone(item):
            owned = origin(item["id"], slot, item.get("extendedProperties", {}).get("private", {}))
        return Event(item["id"], slot, item["etag"],
                     item.get("transparency") != "transparent" and not declined,
                     "date" in item["start"], item.get("htmlLink", ""), owned)

    def get(self, event_id: str):
        try:
            item = self.events.get(calendarId=self.id, eventId=event_id).execute(num_retries=2)
        except HttpError as exc:
            if exc.resp.status in (404, 410):
                return None
            raise
        return self._event(item, self.zone)

    def _items(self, **filters):
        page = None
        while True:
            response = self.events.list(calendarId=self.id, showDeleted=False, maxResults=2500,
                                        pageToken=page, **filters).execute(num_retries=2)
            calendar_zone = ZoneInfo(response.get("timeZone") or self.zone.key)
            for item in response.get("items", []):
                if item.get("status") != "cancelled":
                    yield item, calendar_zone
            page = response.get("nextPageToken")
            if not page:
                break

    def imported(self, source_key):
        """The physical ID can change after deletion. Find moved reimports too."""
        direct = self.get(source_key)
        if direct:
            return direct
        for item, zone in self._items(singleEvents=False, privateExtendedProperty=f"{SOURCE}={source_key}"):
            private = item.get("extendedProperties", {}).get("private", {})
            if private.get(SOURCE) == source_key and private.get(RECORD) == item["id"]:
                return self._event(item, zone)
        return None

    def between(self, start: datetime, end: datetime):
        items = self._items(timeMin=start.isoformat(), timeMax=end.isoformat(),
                            singleEvents=True, orderBy="startTime")
        return sorted((self._event(item, zone) for item, zone in items), key=lambda e: (e.slot.start, e.id))

    def owned_entries(self, window):
        # Unexpanded pages bound the all-dates scan even for infinite recurrences.
        bounds = {"timeMin": window[0].isoformat(), "timeMax": window[1].isoformat()} if window else {}
        fields = ("nextPageToken,timeZone,items(id,etag,status,summary,start,end,location,"
                  "extendedProperties/private,attendees/self,attendeesOmitted,organizer/self,"
                  "recurrence,recurringEventId,eventType)")
        found = []
        for item, zone in self._items(singleEvents=False, fields=fields, **bounds):
            if not self._standalone(item) or not re.fullmatch("[0-9a-f]{32}", item.get("id", "")):
                continue
            event = self._event(item, zone)
            if event.origin and (not window or window[0] <= event.slot.start < window[1]):
                found.append(event)
        return sorted(found, key=lambda e: (e.slot.start, e.id))

    def delete_owned(self, expected):
        reason = deletion_check(expected, self.get(expected.id))
        if reason:
            return reason
        request = self.events.delete(calendarId=self.id, eventId=expected.id)
        request.headers["If-Match"] = expected.version
        try:
            request.execute(num_retries=0)
        except HttpError as exc:
            if exc.resp.status in (404, 410):
                return "already absent"
            if exc.resp.status == 412:
                return "changed"
            raise
        return "deleted"

    def _times(self, slot: Slot):
        return {name: {"dateTime": instant.astimezone(self.zone).isoformat(), "timeZone": self.zone.key}
                for name, instant in (("start", slot.start), ("end", slot.end))}

    def insert(self, event_id: str, slot: Slot):
        body = {"id": event_id, "summary": slot.title, "location": slot.location, **self._times(slot)}
        if IMPORT_KEY.fullmatch(event_id):
            body["extendedProperties"] = {"private": {SOURCE: event_id, RECORD: event_id}}
        try:
            item = self.events.insert(calendarId=self.id, body=body).execute(num_retries=0)
        except HttpError as exc:
            if exc.resp.status != 409:
                raise
            if "extendedProperties" not in body or self.imported(event_id):
                raise ExistingID(event_id) from exc
            # A deleted ID can still be reserved. Keep the logical key for future
            # duplicate checks, but use a fresh physical ID for this reimport.
            self._check_reimport_free(slot)
            body["id"] = uuid4().hex
            body["extendedProperties"]["private"][RECORD] = body["id"]
            item = self.events.insert(calendarId=self.id, body=body).execute(num_retries=0)
        return self._event(item, self.zone)

    def _check_reimport_free(self, slot):
        if any(e.busy or e.slot.same_occurrence(slot) for e in self.between(slot.start, slot.end)):
            raise Occupied("The slot changed. Review the timetable again.")

    def move(self, event_id: str, slot: Slot, version: str):
        request = self.events.patch(calendarId=self.id, eventId=event_id, body=self._times(slot))
        request.headers["If-Match"] = version
        try:
            item = request.execute(num_retries=0)
        except HttpError as exc:
            if exc.resp.status in (404, 410, 412):
                raise StaleEvent("The original event was removed or edited after review.") from exc
            raise
        return self._event(item, self.zone)
