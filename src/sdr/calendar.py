import asyncio
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from .config import Company, Settings

TZ = ZoneInfo("America/Sao_Paulo")
MIN_NOTICE = timedelta(minutes=60)


class Calendar(Protocol):
    async def free_slots(self, now: datetime) -> list[datetime]: ...
    async def create_event(self, start: datetime, title: str, description: str) -> str: ...


def _hm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def compute_slots(now: datetime, busy: list[tuple[datetime, datetime]], company: Company) -> list[datetime]:
    """First free meeting starts on :00/:30, inside business hours, at least MIN_NOTICE ahead."""
    now = now.astimezone(TZ)
    length = timedelta(minutes=company.meeting_minutes)
    open_t, close_t = (_hm(t) for t in company.business_hours)
    earliest = now + MIN_NOTICE
    slots: list[datetime] = []
    day, days_seen = now.date(), 0
    while days_seen < company.slots_horizon_days and len(slots) < company.slots_offered:
        if day.weekday() in company.business_days:
            days_seen += 1
            start = datetime.combine(day, open_t, TZ)
            close = datetime.combine(day, close_t, TZ)
            while start + length <= close and len(slots) < company.slots_offered:
                end = start + length
                if start >= earliest and not any(b0 < end and start < b1 for b0, b1 in busy):
                    slots.append(start)
                start += timedelta(minutes=30)
        day += timedelta(days=1)
    return slots


@dataclass
class FakeCalendar:
    company: Company
    busy: list[tuple[datetime, datetime]] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)

    async def free_slots(self, now: datetime) -> list[datetime]:
        return compute_slots(now, self.busy, self.company)

    async def create_event(self, start: datetime, title: str, description: str) -> str:
        self.events.append({"start": start, "title": title, "description": description})
        self.busy.append((start, start + timedelta(minutes=self.company.meeting_minutes)))
        return f"evt{len(self.events)}"


class GoogleCalendar:
    """The project's own Google calendar. Events never carry attendees, so no email reaches the caller."""

    def __init__(self, service: Any, company: Company, calendar_id: str = "primary") -> None:
        self.service, self.company, self.calendar_id = service, company, calendar_id

    async def free_slots(self, now: datetime) -> list[datetime]:
        horizon = now + timedelta(days=self.company.slots_horizon_days * 2 + 2)
        body = {"timeMin": now.isoformat(), "timeMax": horizon.isoformat(), "items": [{"id": self.calendar_id}]}
        res = await asyncio.to_thread(self.service.freebusy().query(body=body).execute)
        busy = [
            (datetime.fromisoformat(b["start"]), datetime.fromisoformat(b["end"]))
            for b in res["calendars"][self.calendar_id]["busy"]
        ]
        return compute_slots(now, busy, self.company)

    async def create_event(self, start: datetime, title: str, description: str) -> str:
        end = start + timedelta(minutes=self.company.meeting_minutes)
        body = {
            "summary": title,
            "description": description,
            "start": {"dateTime": start.isoformat(), "timeZone": str(TZ)},
            "end": {"dateTime": end.isoformat(), "timeZone": str(TZ)},
        }
        req = self.service.events().insert(calendarId=self.calendar_id, body=body, sendUpdates="none")
        return (await asyncio.to_thread(req.execute))["id"]


def google_calendar(settings: Settings, company: Company) -> GoogleCalendar:
    """Builds the client from an authorized-user token file (OAuth desktop flow done once, offline)."""
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    creds = Credentials.from_authorized_user_file(settings.google_credentials_file)
    return GoogleCalendar(build("calendar", "v3", credentials=creds), company, settings.google_calendar_id)
