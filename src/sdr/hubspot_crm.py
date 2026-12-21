"""CRM adapter over the HubSpot CRM v3 REST API (free CRM; service key in HUBSPOT_TOKEN).

HubSpot's phone search is loosely documented, so phones are written in one format (+55 and national digits)
and every search hit is re-checked with same_phone: a loose match can never pick someone else's contact.
"""

from collections.abc import Awaitable, Callable
from datetime import date, datetime, timezone

from .budget import TZ
from .crm import Contact, CrmError, DealRef, phone_digits, same_phone

Request = Callable[[str, str, dict | None], Awaitable[dict]]
API = "https://api.hubapi.com"
DEAL_TO_CONTACT, NOTE_TO_DEAL, TASK_TO_DEAL = 3, 214, 216
TASK_TYPES = {"call": "CALL", "email": "EMAIL"}  # anything else (e.g. "meeting") is a TODO


def e164(phone: str) -> str:
    d = phone_digits(phone)
    return "+55" + d if len(d) in (10, 11) else "+" + "".join(c for c in phone if c.isdigit())


def _assoc(to_id: str, type_id: int) -> list[dict]:
    return [{"to": {"id": to_id}, "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": type_id}]}]


def _name(props: dict) -> str:
    return " ".join(p for p in (props.get("firstname"), props.get("lastname")) if p).strip()


class HubSpotCrm:
    def __init__(self, request: Request) -> None:
        self._request = request
        self._stages: dict[str, tuple[str, str, bool]] | None = None  # label -> (pipeline id, stage id, closed)

    @classmethod
    def connect(cls, token: str) -> "HubSpotCrm":
        import aiohttp

        async def request(method: str, path: str, body: dict | None = None) -> dict:
            # A session per request: calls run in threads with their own event loops, and an aiohttp
            # session is bound to the loop that made it.
            async with aiohttp.ClientSession(headers={"Authorization": f"Bearer {token}"}) as http:
                async with http.request(method, API + path, json=body) as resp:
                    data = await resp.json(content_type=None) if resp.content_length != 0 else {}
                    if resp.status == 409 and "contacts" in path:
                        raise CrmError("Este e-mail já está em outro contato do CRM.")
                    if resp.status >= 400:
                        raise CrmError(f"HubSpot {resp.status}: {(data or {}).get('message', '')[:200]}")
                    return data or {}
        return cls(request)

    async def _pipeline_stages(self) -> dict[str, tuple[str, str, bool]]:
        if self._stages is None:
            res = await self._request("GET", "/crm/v3/pipelines/deals", None)
            self._stages = {s["label"]: (p["id"], s["id"], s.get("metadata", {}).get("isClosed") == "true")
                            for p in res.get("results", []) for s in p.get("stages", [])}
        return self._stages

    async def _search_phone(self, phone: str) -> dict | None:
        res = await self._request("POST", "/crm/v3/objects/contacts/search", {
            "query": phone_digits(phone), "properties": ["firstname", "lastname", "phone", "email"], "limit": 20})
        return next((c for c in res.get("results", [])
                     if c["properties"].get("phone") and same_phone(c["properties"]["phone"], phone)), None)

    async def find_contact_by_phone(self, phone: str) -> Contact | None:
        found = await self._search_phone(phone)
        if found is None:
            return None
        detail = await self._request("GET", f"/crm/v3/objects/contacts/{found['id']}?associations=deals", None)
        deal_ids = [d["id"] for d in detail.get("associations", {}).get("deals", {}).get("results", [])]
        deals: list[DealRef] = []
        if deal_ids:
            res = await self._request("POST", "/crm/v3/objects/deals/batch/read", {
                "properties": ["dealname", "dealstage", "hs_lastmodifieddate"], "inputs": [{"id": i} for i in deal_ids]})
            closed = {sid for _, sid, is_closed in (await self._pipeline_stages()).values() if is_closed}
            for d in res.get("results", []):
                p = d["properties"]
                if p.get("dealstage") not in closed:
                    updated = date.fromisoformat(p["hs_lastmodifieddate"][:10]) if p.get("hs_lastmodifieddate") else date.min
                    deals.append(DealRef(d["id"], p.get("dealname", ""), updated))
        return Contact(found["id"], _name(found["properties"]), deals)

    async def upsert_contact(self, name: str, phone: str | None, email: str | None,
                             contact_id: str | None = None) -> str:
        first, _, last = name.strip().partition(" ")
        props = {"firstname": first, "lastname": last} | ({"phone": e164(phone)} if phone else {}) \
            | ({"email": email} if email else {})  # never blank out an e-mail the caller didn't give
        if contact_id is None and phone:
            if (found := await self._search_phone(phone)) is not None:
                contact_id = found["id"]
        if contact_id:
            await self._request("PATCH", f"/crm/v3/objects/contacts/{contact_id}", {"properties": props})
            return contact_id
        return (await self._request("POST", "/crm/v3/objects/contacts", {"properties": props}))["id"]

    async def create_deal(self, name: str, contact_id: str, stage_name: str) -> str:
        stages = await self._pipeline_stages()
        if stage_name not in stages:
            raise CrmError(f"Etapa '{stage_name}' não existe no funil. Etapas: {', '.join(stages)}.")
        pipeline, stage, _ = stages[stage_name]
        res = await self._request("POST", "/crm/v3/objects/deals", {
            "properties": {"dealname": name, "pipeline": pipeline, "dealstage": stage},
            "associations": _assoc(contact_id, DEAL_TO_CONTACT)})
        return res["id"]

    async def add_note(self, deal_id: str, text: str) -> None:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        await self._request("POST", "/crm/v3/objects/notes", {
            "properties": {"hs_note_body": text, "hs_timestamp": now}, "associations": _assoc(deal_id, NOTE_TO_DEAL)})

    async def create_task(self, deal_id: str, subject: str, type: str, date: str, hour: str) -> str:
        due = datetime.fromisoformat(f"{date}T{hour}").replace(tzinfo=TZ).astimezone(timezone.utc)
        res = await self._request("POST", "/crm/v3/objects/tasks", {
            "properties": {"hs_task_subject": subject, "hs_task_type": TASK_TYPES.get(type, "TODO"),
                           "hs_task_status": "NOT_STARTED", "hs_timestamp": due.strftime("%Y-%m-%dT%H:%M:%SZ")},
            "associations": _assoc(deal_id, TASK_TO_DEAL)})
        return res["id"]

