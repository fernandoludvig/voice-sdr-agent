"""CRM adapter over rdstation-crm-mcp (Streamable HTTP). The MCP answers in compact text, parsed here."""

import re
from contextlib import AsyncExitStack
from datetime import date
from typing import Any

from .crm import Contact, CrmError, DealRef

# Names come from callers and are echoed by the MCP, so a name may contain "(id: X)". Greedy name groups take
# the last "(id: ...)" before the fixed suffix, and _id takes the last one in the answer.
ID = re.compile(r"\(id: ([^)]+)\)")
CONTACT_LINE = re.compile(r"^- (.+) \(id: ([^)]+)\) \| email:", re.M)
OPEN_DEAL = re.compile(r"^- (.+) \(id: ([^)]+)\) \| status: open(?: \| updated: (\d{4}-\d{2}-\d{2}))?$", re.M)
HEADER = re.compile(r"^# (.+) \(id: ([^)]+)\)$", re.M)


class McpCrm:
    def __init__(self, session: Any, stack: AsyncExitStack | None = None) -> None:
        self.session = session
        self._stack = stack

    @classmethod
    async def connect(cls, url: str, token: str) -> "McpCrm":
        from mcp import ClientSession
        from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

        stack = AsyncExitStack()
        http = await stack.enter_async_context(create_mcp_http_client(headers={"Authorization": f"Bearer {token}"}))
        read, write = await stack.enter_async_context(streamable_http_client(url, http_client=http))
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        return cls(session, stack)

    async def close(self) -> None:
        if self._stack:
            await self._stack.aclose()

    async def _call(self, tool: str, args: dict) -> str:
        res = await self.session.call_tool(tool, args)
        text = "\n".join(c.text for c in res.content if getattr(c, "type", "") == "text")
        if res.is_error:
            raise CrmError(text)
        return text

    def _id(self, text: str) -> str:
        ids = ID.findall(text)
        if not ids:
            raise CrmError(f"Unexpected MCP answer: {text[:200]}")
        return ids[-1]

    async def find_contact_by_phone(self, phone: str) -> Contact | None:
        found = CONTACT_LINE.search(await self._call("rdcrm_search_contacts", {"phone": phone}))
        if not found:
            return None
        # shortcut: with several contacts on one number, the first listed wins; ask the caller if that bites.
        detail = await self._call("rdcrm_get_contact", {"contact_id": found.group(2)})
        header = HEADER.search(detail)
        deals = [
            DealRef(m.group(2), m.group(1), date.fromisoformat(m.group(3)) if m.group(3) else date.min)
            for m in OPEN_DEAL.finditer(detail)
        ]
        return Contact(found.group(2), header.group(1) if header else found.group(1), deals)

    async def upsert_contact(self, name: str, phone: str, email: str | None, contact_id: str | None = None) -> str:
        # shortcut: a browser caller may have no phone; untested against the real MCP (no RD account, cost-zero decision)
        args = {"name": name} | ({"phone": phone} if phone else {}) | ({"email": email} if email else {})
        args |= {"contact_id": contact_id} if contact_id else {"match_by": "phone"}
        return self._id(await self._call("rdcrm_upsert_contact", args))

    async def create_deal(self, name: str, contact_id: str, stage_name: str) -> str:
        args = {"name": name, "contact_id": contact_id, "stage_name": stage_name}
        return self._id(await self._call("rdcrm_create_deal", args))

    async def add_note(self, deal_id: str, text: str) -> None:
        await self._call("rdcrm_add_note", {"deal_id": deal_id, "text": text})

    async def create_task(self, deal_id: str, subject: str, type: str, date: str, hour: str) -> str:
        args = {"deal_id": deal_id, "subject": subject, "type": type, "date": date, "hour": hour}
        return self._id(await self._call("rdcrm_create_task", args))
