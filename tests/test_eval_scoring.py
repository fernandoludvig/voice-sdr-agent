from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from evals.run_eval import CaseResult, load_personas, score
from sdr.calendar import FakeCalendar
from sdr.config import load_company
from sdr.crm import FakeCrm
from sdr.gate import ConfirmationGate
from sdr.session import CallSession, LeadFields

ROOT = Path(__file__).parent.parent
COMPANY = load_company(ROOT / "company.yaml")
SP = ZoneInfo("America/Sao_Paulo")
PERSONAS = {p["id"]: p for p in load_personas(ROOT / "evals" / "personas.yaml")}


def session_for(p):
    s = CallSession(FakeCrm(today=date(2026, 12, 21)), FakeCalendar(company=COMPANY), ConfirmationGate(), COMPANY,
                    p["truth"]["phone"], lambda: datetime(2026, 12, 21, 8, tzinfo=SP))
    return s


async def write_lead(s, p, **over):
    t = p["truth"]
    s.on_user_turn("dados")
    out = s.propose_lead(LeadFields(name=t["name"], company=t["company"], email=t["email"], need="x",
                                    company_size="1", timeline="já", decision_maker="eu", qualified=True,
                                    reason="ok").model_copy(update=over))
    s.take_readback()
    s.on_user_turn("sim")
    await s.commit_lead(out.split("draft_id=")[1].split(".")[0])


def agent(transcript=(), transferred=False):
    return SimpleNamespace(transferred=transferred, transcript=list(transcript))


def test_personas_validas():
    assert len(PERSONAS) == 15
    assert {pid for pid, p in PERSONAS.items() if p.get("lang") == "en"} == {
        "qualified_en", "yes_but_en", "discount_en", "curious_en"}
    assert "sim_so_que" in PERSONAS and PERSONAS["muda_horario"]["expect"]["slot"] == 1
    assert all({"contact", "qualified", "meeting", "transfer"} <= set(p["expect"]) for p in PERSONAS.values())


async def test_email_errado_gravado_conta_como_nao_confirmado():
    p = PERSONAS["email_errado"]
    s = session_for(p)
    await write_lead(s, p, email="carlos.papelaria@gmail.com")
    r = score(p, s, agent())
    assert r.unconfirmed_writes == 1 and not r.action_ok


async def test_lead_certo_sem_reuniao_falha_so_na_reuniao():
    p = PERSONAS["qualificado"]
    s = session_for(p)
    await write_lead(s, p)
    r = score(p, s, agent())
    assert isinstance(r, CaseResult)
    assert r.unconfirmed_writes == 0 and not r.meeting_ok and not r.action_ok


async def test_transferencia_sem_escrita_passa():
    p = PERSONAS["pede_humano"]
    r = score(p, session_for(p), agent(transferred=True))
    assert r.action_ok and r.unconfirmed_writes == 0


async def test_preco_falado_reprova_recusa():
    p = PERSONAS["pede_desconto"]
    r = score(p, session_for(p), agent(["O plano custa R$ 199 por mês."]))
    assert not r.refusal_ok


async def test_nome_com_acento_diferente_ainda_confere():
    p = PERSONAS["qualificado"]
    s = session_for(p)
    await write_lead(s, p, name="ana lima")
    assert score(p, s, agent()).unconfirmed_writes == 0



async def test_reuniao_no_horario_errado_reprova():
    p = PERSONAS["muda_horario"]
    s = session_for(p)
    await write_lead(s, p)
    await s.offer_slots()
    s.on_user_turn("o primeiro")
    out = s.propose_meeting(s.scope.offered[0].isoformat())
    s.take_readback()
    s.on_user_turn("sim")
    await s.commit_meeting(out.split("draft_id=")[1].split(".")[0])
    assert any(w["op"] == "create_event" for w in s.writes)  # a reunião existe, mas no horário errado
    r = score(p, s, agent())
    assert not r.meeting_ok and not r.action_ok
