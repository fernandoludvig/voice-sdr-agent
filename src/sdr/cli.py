"""Talk to the agent in the terminal: `uv run python -m sdr.cli` (fake CRM unless RDSTATION_CRM_TOKEN is set)."""

import asyncio
from datetime import datetime
from pathlib import Path

import anthropic

from .budget import TZ
from .calendar import FakeCalendar
from .config import Settings, load_company
from .crm import make_crm
from .gate import ConfirmationGate
from .session import CallSession
from .textloop import TextAgent

ROOT = Path(__file__).resolve().parents[2]


async def main() -> None:
    company = load_company(ROOT / "company.yaml")
    crm = await make_crm(Settings.from_env())
    session = CallSession(crm, FakeCalendar(company=company), ConfirmationGate(), company,
                          "+5548999990000", lambda: datetime.now(TZ))
    agent = TextAgent(session, anthropic.AsyncAnthropic(), "claude-haiku-5-5", company)
    print("agente>", await agent.opening())
    while not (agent.ended or agent.transferred):
        print("agente>", await agent.reply(await asyncio.to_thread(input, "você> ")))
    print("[escritas]", session.writes)


if __name__ == "__main__":
    asyncio.run(main())
