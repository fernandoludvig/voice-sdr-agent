import re
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from .config import Settings


class CrmError(Exception):
    """The CRM refused an operation; the message is safe to show the model."""


@dataclass(frozen=True)
class DealRef:
    id: str
    name: str
    updated: date


@dataclass(frozen=True)
class Contact:
    id: str
    name: str
    open_deals: list[DealRef]


class Crm(Protocol):
    async def find_contact_by_phone(self, phone: str) -> Contact | None: ...
    async def upsert_contact(self, name: str, phone: str, email: str | None, contact_id: str | None = None) -> str:
        """Updates `contact_id` when given; otherwise matches only by phone (never by email, which could be
        someone else's) and creates the contact when the phone is new."""
    async def create_deal(self, name: str, contact_id: str, stage_name: str) -> str: ...
    async def add_note(self, deal_id: str, text: str) -> None: ...
    async def create_task(self, deal_id: str, subject: str, type: str, date: str, hour: str) -> str: ...


def phone_digits(raw: str) -> str:
    """National digits only; same rule as rdstation-crm-mcp's phoneDigits."""
    d = re.sub(r"\D", "", raw)
    return d[2:] if len(d) >= 12 and d.startswith("55") else d


def same_phone(a: str, b: str) -> bool:
    da = phone_digits(a)
    return len(da) >= 10 and da == phone_digits(b)


@dataclass
class FakeCrm:
    """In-memory CRM with the same behavior the agent relies on from the MCP. `calls` records every write."""

    contacts: dict[str, dict] = field(default_factory=dict)
    deals: dict[str, dict] = field(default_factory=dict)
    calls: list[tuple[str, dict]] = field(default_factory=list)
    today: date = field(default_factory=date.today)

    def _id(self, prefix: str, table: dict) -> str:
        return f"{prefix}{len(table) + 1}"

    async def find_contact_by_phone(self, phone: str) -> Contact | None:
        for cid, c in self.contacts.items():
            if c["phone"] and same_phone(c["phone"], phone):
                deals = [
                    DealRef(did, d["name"], d["updated"])
                    for did, d in self.deals.items()
                    if d["contact_id"] == cid and d["open"]
                ]
                return Contact(cid, c["name"], deals)
        return None

    async def upsert_contact(self, name: str, phone: str, email: str | None, contact_id: str | None = None) -> str:
        self.calls.append(("upsert_contact", {"name": name, "phone": phone, "email": email, "contact_id": contact_id}))
        if contact_id is not None and contact_id not in self.contacts:
            raise CrmError(f"Contact {contact_id} not found.")
        match = contact_id or next((cid for cid, c in self.contacts.items()
                                    if phone and c["phone"] and same_phone(c["phone"], phone)), None)
        cid = match or self._id("contact", self.contacts)
        self.contacts[cid] = {"name": name, "phone": phone, "email": email}
        return cid

    async def create_deal(self, name: str, contact_id: str, stage_name: str) -> str:
        if contact_id not in self.contacts:
            raise CrmError(f"Contact {contact_id} not found.")
        self.calls.append(("create_deal", {"name": name, "contact_id": contact_id, "stage_name": stage_name}))
        did = self._id("deal", self.deals)
        self.deals[did] = {"name": name, "contact_id": contact_id, "stage": stage_name, "open": True,
                           "updated": self.today, "notes": [], "tasks": []}
        return did

    async def add_note(self, deal_id: str, text: str) -> None:
        if deal_id not in self.deals:
            raise CrmError(f"Deal {deal_id} not found.")
        self.calls.append(("add_note", {"deal_id": deal_id, "text": text}))
        self.deals[deal_id]["notes"].append(text)

    async def create_task(self, deal_id: str, subject: str, type: str, date: str, hour: str) -> str:
        if deal_id not in self.deals:
            raise CrmError(f"Deal {deal_id} not found.")
        args = {"deal_id": deal_id, "subject": subject, "type": type, "date": date, "hour": hour}
        self.calls.append(("create_task", args))
        self.deals[deal_id]["tasks"].append(args)
        return f"task{sum(len(d['tasks']) for d in self.deals.values())}"


async def make_crm(settings: Settings) -> Crm:
    """HubSpot when HUBSPOT_TOKEN is set, RD Station via MCP when RDSTATION_CRM_TOKEN is, else the in-memory fake."""
    if settings.hubspot_token:
        from .hubspot_crm import HubSpotCrm

        return HubSpotCrm.connect(settings.hubspot_token)
    if not settings.rd_token:
        return FakeCrm()
    from .mcp_crm import McpCrm

    return await McpCrm.connect(settings.rd_mcp_url, settings.rd_token)
