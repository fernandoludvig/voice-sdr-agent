from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from sdr.calendar import FakeCalendar
from sdr.config import load_company
from sdr.crm import FakeCrm
from sdr.gate import ConfirmationGate
from sdr.session import CallSession, LeadFields
from sdr.tools import TOOLS, run_tool

SP = ZoneInfo("America/Sao_Paulo")
COMPANY = load_company(Path(__file__).parent.parent / "company.yaml")
NOW = datetime(2026, 12, 21, 8, tzinfo=SP)  # segunda
CALLER = "+5548999990000"


def lead(**kw):
    base = dict(name="Ana Lima", company="Acme", email="ana@acme.com", phone=CALLER, need="controle de estoque",
                company_size="12", timeline="janeiro", decision_maker="ela e o sócio", qualified=True,
                reason="dor clara e prazo curto")
    return LeadFields(**(base | kw))


def make(crm=None):
    crm = crm or FakeCrm(today=date(2026, 12, 21))
    cal = FakeCalendar(company=COMPANY)
    s = CallSession(crm, cal, ConfirmationGate(), COMPANY, CALLER, lambda: NOW)
    return s, crm, cal


def draft_id(text):
    return text.split("draft_id=")[1].split(".")[0]


async def confirmed_lead(s, **kw):
    s.on_user_turn("é a Ana, da Acme")
    out = s.propose_lead(lead(**kw))
    s.on_user_turn("sim")
    return await s.commit_lead(draft_id(out))


async def test_lookup_reusa_contato():
    s, crm, _ = make()
    cid = await crm.upsert_contact("Ana Lima", "(48) 99999-0000", "ana@acme.com")
    old = await crm.create_deal("Acme - velho", cid, "Novo lead")
    crm.deals[old]["updated"] = date(2026, 1, 1)
    recent = await crm.create_deal("Acme - recente", cid, "Novo lead")
    crm.calls.clear()
    text = await s.lookup_caller()
    assert "Ana Lima" in text and "Acme - recente" in text
    await confirmed_lead(s)
    assert [c for c in crm.calls if c[0] == "create_deal"] == []
    assert crm.calls[-1] == ("add_note", {"deal_id": recent, "text": crm.deals[recent]["notes"][-1]})
    assert len(crm.contacts) == 1


async def test_lookup_numero_novo():
    s, _, _ = make()
    assert "novo" in (await s.lookup_caller()).lower()


async def test_commit_lead_sem_confirmacao_nao_escreve():
    s, crm, _ = make()
    s.on_user_turn("oi")
    out = s.propose_lead(lead())
    s.on_user_turn("não, o e-mail está errado")
    text = await s.commit_lead(draft_id(out))
    assert "não gravado" in text.lower()
    assert crm.calls == [] and s.writes == []


async def test_commit_lead_grava_exatamente_o_rascunho():
    s, crm, _ = make()
    await confirmed_lead(s)
    assert crm.calls[0] == ("upsert_contact", {"name": "Ana Lima", "phone": CALLER, "email": "ana@acme.com"})
    assert crm.calls[1][1]["stage_name"] == "Novo lead"
    note = crm.calls[2][1]["text"]
    assert "controle de estoque" in note and "Qualificado: sim" in note
    assert {w["draft_id"] for w in s.writes} == {s.writes[0]["draft_id"]}


async def test_commit_lead_sem_email():
    s, crm, _ = make()
    text = await confirmed_lead(s, email=None)
    assert "gravado" in text.lower()
    assert crm.calls[0][1]["email"] is None
    assert crm.calls[1][1]["contact_id"] == "contact1"


async def test_nao_qualificado_grava_sem_reuniao():
    s, crm, _ = make()
    await confirmed_lead(s, qualified=False, reason="só pesquisando")
    assert "Qualificado: não — só pesquisando" in crm.calls[2][1]["text"]
    assert "não" in (await s.offer_slots()).lower()


async def test_offer_slots_exige_lead_gravado():
    s, _, _ = make()
    assert "primeiro" in (await s.offer_slots()).lower()


async def test_meeting_slot_fora_da_lista_recusado():
    s, _, _ = make()
    await confirmed_lead(s)
    await s.offer_slots()
    out = s.propose_meeting("2026-12-21T15:00:00-03:00")
    assert "draft_id" not in out


async def test_commit_meeting_cria_evento_e_tarefa_no_deal_do_escopo():
    s, crm, cal = make()
    await confirmed_lead(s)
    deal = crm.calls[1] and next(iter(crm.deals))
    await s.offer_slots()
    s.on_user_turn("pode ser às nove")
    out = s.propose_meeting("2026-12-21T09:00:00-03:00")
    s.on_user_turn("isso")
    text = await s.commit_meeting(draft_id(out))
    assert "marcad" in text.lower()
    assert cal.events[0]["start"] == datetime(2026, 12, 21, 9, tzinfo=SP)
    assert "ana@acme.com" in cal.events[0]["description"]
    assert crm.calls[-1] == ("create_task", {"deal_id": deal, "subject": "Reunião com Ana Lima", "type": "meeting",
                                             "date": "2026-12-21", "hour": "09:00"})


async def test_commit_meeting_sem_confirmacao():
    s, crm, cal = make()
    await confirmed_lead(s)
    await s.offer_slots()
    s.on_user_turn("pode ser às nove")
    out = s.propose_meeting("2026-12-21T09:00:00-03:00")
    s.on_user_turn("na verdade prefiro outro dia")
    await s.commit_meeting(draft_id(out))
    assert cal.events == [] and crm.calls[-1][0] == "add_note"


def test_ferramentas_expostas():
    assert [t.name for t in TOOLS] == ["lookup_caller", "propose_lead", "commit_lead", "offer_slots",
                                       "propose_meeting", "commit_meeting"]
    for t in TOOLS:
        assert not {"deal_id", "contact_id"} & set(t.input_model.model_json_schema().get("properties", {}))


async def test_run_tool_argumento_invalido_vira_texto():
    s, _, _ = make()
    out = await run_tool(s, "propose_lead", {"name": "Ana"})
    assert "inválid" in out.lower()


async def test_run_tool_desconhecida():
    s, _, _ = make()
    assert "desconhecida" in (await run_tool(s, "close_deal", {})).lower()


async def test_falha_da_agenda_vira_texto():
    s, crm, cal = make()

    async def boom(*a, **k):
        raise RuntimeError("google fora do ar")

    cal.create_event = boom
    await confirmed_lead(s)
    await s.offer_slots()
    s.on_user_turn("às nove")
    out = s.propose_meeting("2026-12-21T09:00:00-03:00")
    s.on_user_turn("sim")
    text = await s.commit_meeting(draft_id(out))
    assert "agenda" in text.lower() and crm.calls[-1][0] == "add_note"


async def test_falha_ao_buscar_horarios_vira_texto():
    s, _, cal = make()

    async def boom(*a, **k):
        raise RuntimeError("google fora do ar")

    cal.free_slots = boom
    await confirmed_lead(s)
    assert "vendedor" in (await s.offer_slots()).lower()
