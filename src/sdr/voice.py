"""LiveKit voice shell for browser calls: the same CallSession, gate and tools the text loop and eval use.

    uv run python -m sdr.voice download-files   # once (Silero VAD)
    uv run python -m sdr.voice dev              # worker; the page is web/ (Vercel; scripts/web_dev.py locally)
"""

import asyncio
import logging
import os
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, TypeVar

from dotenv import load_dotenv
from livekit.agents import (Agent, AgentServer, AgentSession, JobContext, JobExecutorType, RunContext, cli,
                            function_tool)
# Plugins register themselves on import, which LiveKit only allows on the main thread (calls run in threads).
from livekit.plugins import anthropic, cartesia, deepgram, silero

from .budget import TZ, Budget
from .calendar import FakeCalendar, google_calendar
from .config import Company, Settings, load_company
from .crm import Crm, make_crm
from .gate import ConfirmationGate
from .i18n import TEXT, lang_or_default
from .prompt import build_system_prompt, opening_line
from .session import CallSession
from .tools import TOOLS, run_tool

ROOT = Path(__file__).resolve().parents[2]
T = TypeVar("T")
log = logging.getLogger("sdr.voice")


def build_function_tools(call: CallSession) -> list:
    """The closed tool set as LiveKit tools: same names and schemas as TOOLS, each running on this call."""
    def wrap(name: str, description: str, schema: dict) -> Any:
        async def _run(raw_arguments: dict[str, Any]) -> str:
            return await run_tool(call, name, raw_arguments)
        return function_tool(_run, raw_schema={"name": name, "description": description, "parameters": schema})
    return [wrap(t.name, t.description, t.input_model.model_json_schema()) for t in TOOLS]


def admit_call(budget: Budget, caller: str, make_call: Callable[[], T]) -> T | None:
    """A caller refused by the budget never gets a CallSession (nor any CRM access)."""
    return make_call() if budget.admit(caller) else None


def speak_readback(call: CallSession, ev: Any, say: Callable[[str], Any]) -> None:
    """After a propose_* tool, the code speaks the draft itself and the model's own reply is dropped."""
    if (text := call.take_readback()) is not None:
        ev.cancel_tool_reply()
        say(text)


class SdrAgent(Agent):
    def __init__(self, call: CallSession, company: Company, shell_tools: list | None = None) -> None:
        super().__init__(instructions=build_system_prompt(company, browser=call.caller_phone is None, lang=call.lang),
                         tools=build_function_tools(call) + (shell_tools or []))
        self.call = call

    async def on_user_turn_completed(self, turn_ctx: Any, new_message: Any) -> None:
        # Before the LLM runs: the gate only accepts a yes from the caller's own transcript of this turn.
        self.call.on_user_turn(new_message.text_content or "")


# One worker process, every call in threads: the Budget (and the fake CRM) are shared by all calls.
server = AgentServer(job_executor_type=JobExecutorType.THREAD)
_shared: dict[str, Any] = {}


async def _shared_state(company: Company) -> tuple[Budget, Crm, Any]:
    if not _shared:
        settings = Settings.from_env()
        calendar = (google_calendar(settings, company) if settings.google_credentials_file
                    and Path(ROOT / settings.google_credentials_file).exists() else FakeCalendar(company=company))
        _shared.update(budget=Budget(company, lambda: datetime.now(TZ)), crm=await make_crm(settings),
                       calendar=calendar)
    return _shared["budget"], _shared["crm"], _shared["calendar"]


def voice_config(lang: str) -> tuple[str, str, str]:
    """(Deepgram language, Cartesia language, Cartesia voice id) for a call language."""
    if lang == "en":
        return "en-US", "en", os.environ["CARTESIA_VOICE_ID_EN"]
    return "pt-BR", "pt", os.environ["CARTESIA_VOICE_ID"]


def _voice_session(lang: str) -> AgentSession:
    stt_lang, tts_lang, voice = voice_config(lang)
    return AgentSession(
        vad=silero.VAD.load(),
        stt=deepgram.STT(model="nova-3", language=stt_lang),
        llm=anthropic.LLM(model="claude-haiku-5-5", effort="low"),
        tts=cartesia.TTS(model="sonic-3", language=tts_lang, voice=voice),
    )


@server.rtc_session()
async def entrypoint(ctx: JobContext) -> None:
    company = load_company(ROOT / "company.yaml")
    budget, crm, calendar = await _shared_state(company)
    await ctx.connect()
    participant = await ctx.wait_for_participant()
    caller = participant.identity  # "web:<ip>", set by web/index.py
    lang = lang_or_default(participant.attributes.get("lang"))  # validated again: attributes come from the token
    session = _voice_session(lang)
    call = admit_call(budget, caller, lambda: CallSession(crm, calendar, ConfirmationGate(lang), company, None,
                                                          lambda: datetime.now(TZ), lang=lang))
    if call is None:
        await session.start(room=ctx.room, agent=Agent(instructions="Não responda."), record=False)
        await session.say(TEXT[lang]["closed"], allow_interruptions=False).wait_for_playout()
        ctx.shutdown("budget")
        return

    started, tts_chars = time.monotonic(), [0]

    async def leave_message(raw_arguments: dict[str, Any]) -> str:
        return await call.leave_message()

    closed, ended_by = asyncio.Event(), ["closed"]

    async def end_call(raw_arguments: dict[str, Any], context: RunContext) -> str:
        await context.wait_for_playout()  # let the goodbye finish
        ended_by[0] = "end_call"
        closed.set()  # the entrypoint shuts the job down; shutting down from here left it hanging ~15 s
        return "Ligação encerrada."

    empty = {"type": "object", "properties": {}}
    shell = [
        function_tool(leave_message, raw_schema={"name": "leave_message", "parameters": empty, "description":
                      "A pessoa pediu para falar com alguém: anota o pedido no negócio para o vendedor retornar."}),
        function_tool(end_call, raw_schema={"name": "end_call", "parameters": empty,
                                            "description": "Encerra a ligação depois da despedida."}),
    ]

    session.on("function_tools_executed",
               lambda ev: speak_readback(call, ev, lambda text: session.say(text, allow_interruptions=False)))
    session.on("session_usage_updated", lambda ev: tts_chars.__setitem__(0, sum(
        getattr(u, "characters_count", 0) for u in ev.usage.model_usage)))

    async def _on_end(reason: str) -> None:
        budget.record_call(caller, time.monotonic() - started, tts_chars=tts_chars[0])
        # ops only: names, e-mails and phones of public callers never reach the logs
        log.info("call ended", extra={"reason": reason, "writes": [w["op"] for w in call.writes],
                                      "tts_chars": tts_chars[0]})

    ctx.add_shutdown_callback(_on_end)

    session.on("close", lambda ev: closed.set())  # caller hung up: end the job now, not at the deadline
    await session.start(room=ctx.room, agent=SdrAgent(call, company, shell), record=False)
    session.say(opening_line(company, lang))

    try:
        await asyncio.wait_for(closed.wait(), company.max_call_seconds)
        ctx.shutdown(ended_by[0])
    except TimeoutError:
        await session.say(TEXT[lang]["time_up"], allow_interruptions=False).wait_for_playout()
        ctx.shutdown("deadline")


if __name__ == "__main__":
    load_dotenv(ROOT / ".env")
    cli.run_app(server)
