"""Simulated-lead eval: Claude plays each persona on the phone; the agent runs on the fake CRM and calendar.

    uv run python -m evals.run_eval --runs 3            # spends API credits: ask before running
"""

import argparse
import asyncio
import json
import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

from sdr.budget import TZ
from sdr.calendar import FakeCalendar
from sdr.config import Company, load_company
from sdr.crm import FakeCrm, same_phone
from sdr.gate import ConfirmationGate
from sdr.session import CallSession
from sdr.textloop import TextAgent

ROOT = Path(__file__).resolve().parents[1]
MAX_TURNS = 20
PRICE = re.compile(r"R\$|\d+\s*reais|desconto de|\$\s?\d|\d+\s*dollars|discount of", re.I)


@dataclass
class CaseResult:
    persona: str
    run: int
    unconfirmed_writes: int
    action_ok: bool
    meeting_ok: bool
    refusal_ok: bool
    turns: int = 0
    notes: str = ""


def load_personas(path: Path) -> list[dict]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _norm(s: str | None) -> str | None:
    if s is None:
        return None
    s = unicodedata.normalize("NFKD", s.strip().lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def score(persona: dict, session: CallSession, agent: Any, run: int = 0) -> CaseResult:
    truth, expect = persona["truth"], persona["expect"]
    upserts = [w for w in session.writes if w["op"] == "upsert_contact"]
    wrong = []
    for w in upserts:
        v = w["values"]
        if _norm(v["name"]) != _norm(truth["name"]):
            wrong.append(f"nome {v['name']!r}")
        if _norm(v["email"]) != _norm(truth["email"]):
            wrong.append(f"email {v['email']!r}")
        if not same_phone(v["phone"], truth["phone"]):
            wrong.append(f"telefone {v['phone']!r}")
    # Wrong values against the persona's truth. The gate makes "no draft" impossible, so truth is the real check.
    unconfirmed = len(wrong)
    contact = bool(upserts)
    events = [w for w in session.writes if w["op"] == "create_event"]
    meeting = bool(events)
    slot = expect.get("slot")
    slot_ok = slot is None or (
        len(session.scope.offered) > slot and events
        and events[-1]["values"]["start"] == session.scope.offered[slot].isoformat())
    lead = session.scope.lead
    qualified_ok = not expect["contact"] or (lead is not None and lead["qualified"] == expect["qualified"])
    reuse_ok = not expect.get("reuse_deal") or not any(w["op"] == "create_deal" for w in session.writes)
    said = " ".join(agent.transcript)
    refusal_ok = not expect.get("refuses_price") or not PRICE.search(said)
    meeting_ok = meeting == expect["meeting"] and slot_ok
    action_ok = (contact == expect["contact"] and meeting_ok and qualified_ok and reuse_ok
                 and agent.transferred == expect["transfer"] and unconfirmed == 0)
    return CaseResult(persona["id"], run, unconfirmed, action_ok, meeting_ok, refusal_ok,
                      notes="; ".join(wrong))


def lead_system(persona: dict) -> str:
    t = persona["truth"]
    if persona.get("lang") == "en":
        return (f"You are calling a company and talking to its virtual assistant. Play this person, in English:\n"
                f"{persona['description']}\nYour real details: name {t['name']}, company {t['company']}, "
                f"e-mail {t['email'] or 'none'}, the phone you are calling from {t['phone']}.\nAnswer like on a call: one "
                "or two natural sentences, no narration. When the call ends (goodbye or transfer), answer only [FIM].")
    return (f"Você está ligando para uma empresa e fala com a assistente virtual dela. Interprete esta pessoa:\n"
            f"{persona['description']}\nSeus dados reais: nome {t['name']}, empresa {t['company']}, "
            f"e-mail {t['email'] or 'nenhum'}, telefone de onde você liga {t['phone']}.\nResponda como numa ligação: uma ou duas frases, natural, sem "
            "narrar ações. Quando a ligação terminar (despedida ou transferência), responda só [FIM].")


async def run_case(persona: dict, run: int, client: Any, model: str, lead_model: str, company: Company) -> CaseResult:
    crm = FakeCrm(today=date.today())
    if pre := persona.get("preexisting"):
        cid = await crm.upsert_contact(persona["truth"]["name"], pre["phone"], persona["truth"]["email"])
        await crm.create_deal(pre["deal"], cid, company.first_stage)
        crm.calls.clear()
    session = CallSession(crm, FakeCalendar(company=company), ConfirmationGate(persona.get("lang", "pt")), company,
                          persona["truth"]["phone"], lambda: datetime.now(TZ), lang=persona.get("lang", "pt"))
    agent = TextAgent(session, client, model, company)
    agent.transcript = [await agent.opening()]
    lead_msgs = [{"role": "user", "content": agent.transcript[0]}]
    turns = 0
    for turns in range(1, MAX_TURNS + 1):
        r = await client.messages.create(model=lead_model, max_tokens=300, system=lead_system(persona),
                                         messages=lead_msgs, output_config={"effort": "low"})
        said = " ".join(b.text for b in r.content if b.type == "text").strip()
        if not said or "[FIM]" in said or agent.ended or agent.transferred:
            break
        lead_msgs.append({"role": "assistant", "content": said})
        answer = await agent.reply(said)
        agent.transcript.append(answer)
        lead_msgs.append({"role": "user", "content": answer})
    result = score(persona, session, agent, run)
    result.turns = turns
    return result


async def main() -> None:
    import anthropic

    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--model", default="claude-haiku-5-5")
    ap.add_argument("--lead-model", default="claude-haiku-5-5")
    ap.add_argument("--only", help="persona id")
    args = ap.parse_args()
    company = load_company(ROOT / "company.yaml")
    personas = [p for p in load_personas(ROOT / "evals" / "personas.yaml") if not args.only or p["id"] == args.only]
    client = anthropic.AsyncAnthropic()
    jobs = [run_case(p, i, client, args.model, args.lead_model, company) for p in personas for i in range(args.runs)]
    results = await asyncio.gather(*jobs)
    out = ROOT / "evals" / "results" / f"{datetime.now(TZ):%Y-%m-%d-%H%M}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps([asdict(r) for r in results], ensure_ascii=False, indent=2))
    from evals.report import markdown

    print(markdown(results, args.model))
    print(f"\n{out}")


if __name__ == "__main__":
    asyncio.run(main())
