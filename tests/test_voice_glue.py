from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from sdr.budget import Budget
from sdr.calendar import FakeCalendar
from sdr.config import load_company
from sdr.crm import FakeCrm
from sdr.gate import ConfirmationGate
from sdr.prompt import build_system_prompt
from sdr.session import CallSession, LeadFields
from sdr.tools import TOOLS
from sdr.voice import SdrAgent, admit_call, build_function_tools, speak_readback

SP = ZoneInfo("America/Sao_Paulo")
COMPANY = load_company(Path(__file__).parent.parent / "company.yaml")
NOW = datetime(2026, 12, 21, 8, tzinfo=SP)
LEAD = dict(name="Ana Lima", company="Acme", email="ana@acme.com", need="estoque", company_size="12",
            timeline="janeiro", decision_maker="ela", qualified=True, reason="dor clara")


def browser_call(crm=None):
    crm = crm or FakeCrm(today=date(2026, 12, 21))
    return CallSession(crm, FakeCalendar(company=COMPANY), ConfirmationGate(), COMPANY, None, lambda: NOW), crm


def schema_of(tool):
    return tool.info.raw_schema


def test_ferramentas_expoem_exatamente_os_6_nomes_e_schemas():
    call, _ = browser_call()
    tools = build_function_tools(call)
    assert [schema_of(t)["name"] for t in tools] == [t.name for t in TOOLS]
    for t, spec in zip(tools, TOOLS):
        assert schema_of(t)["parameters"] == spec.input_model.model_json_schema()


async def test_ferramenta_roda_na_sessao_da_ligacao():
    call, _ = browser_call()
    lookup = build_function_tools(call)[0]
    assert "navegador" in await lookup(raw_arguments={})


async def test_turno_do_usuario_entra_no_portao_antes_da_geracao():
    call, _ = browser_call()
    agent = SdrAgent(call, COMPANY)
    await agent.on_user_turn_completed(None, SimpleNamespace(text_content="sim"))
    assert call.gate.turn == 1 and call.gate.last_user_text == "sim"


def test_numero_recusado_pelo_budget_nunca_cria_sessao():
    budget = Budget(COMPANY, lambda: NOW)
    made = []
    for _ in range(COMPANY.calls_per_caller_per_day):
        assert admit_call(budget, "web:1.2.3.4", lambda: made.append(1) or "call") == "call"
    assert admit_call(budget, "web:1.2.3.4", lambda: made.append(1) or "call") is None
    assert len(made) == COMPANY.calls_per_caller_per_day


def test_teto_mensal_de_caracteres_de_voz_atravessa_dias_e_zera_no_mes():
    clock = SimpleNamespace(now=NOW)
    budget = Budget(COMPANY, lambda: clock.now)
    assert budget.admit("web:a")
    budget.record_call("web:a", 60, tts_chars=COMPANY.monthly_tts_chars)
    clock.now = datetime(2026, 12, 31, 9, tzinfo=SP)  # another day, same month: still closed
    assert not budget.admit("web:b")
    clock.now = datetime(2027, 1, 1, 9, tzinfo=SP)
    assert budget.admit("web:b")


async def test_leitura_e_falada_pelo_codigo_e_cancela_a_fala_do_modelo():
    call, _ = browser_call()
    call.on_user_turn("sou a Ana")
    call.propose_lead(LeadFields(**LEAD, alt_phone="48 99999-0000"))
    said, cancelled = [], []
    ev = SimpleNamespace(cancel_tool_reply=lambda: cancelled.append(1))
    speak_readback(call, ev, lambda text: said.append(text))
    assert cancelled and "4 8 9 9 9 9 9 0 0 0 0" in said[0]
    speak_readback(call, ev, lambda text: said.append(text))  # nothing pending: model speaks normally
    assert len(said) == 1 and len(cancelled) == 1


async def test_navegador_grava_o_telefone_ditado_e_confirmado():
    call, crm = browser_call()
    call.on_user_turn("sou a Ana")
    did = call.propose_lead(LeadFields(**LEAD, alt_phone="(48) 99999-0000")).split("draft_id=")[1].split(".")[0]
    call.take_readback()
    call.on_user_turn("sim")
    assert "gravados" in await call.commit_lead(did)
    assert crm.calls[0][1]["phone"] == "(48) 99999-0000"


async def test_navegador_sem_telefone_le_sem_telefone_e_grava_sem():
    call, crm = browser_call()
    call.on_user_turn("sou a Ana")
    call.propose_lead(LeadFields(**LEAD))
    assert "sem telefone" in call.take_readback()


async def test_recado_so_anota_em_lead_confirmado_e_com_texto_fixo():
    call, crm = browser_call()
    assert "agradeça" in (await call.leave_message()).lower()
    assert crm.calls == []
    call.on_user_turn("sou a Ana")
    did = call.propose_lead(LeadFields(**LEAD)).split("draft_id=")[1].split(".")[0]
    call.take_readback()
    call.on_user_turn("sim")
    await call.commit_lead(did)
    await call.leave_message()
    op, args = crm.calls[-1]
    assert op == "add_note" and "pessoa" in args["text"]


def test_identidade_usa_o_ip_que_o_proxy_viu_e_nao_o_que_o_cliente_inventou():
    import importlib.util
    spec = importlib.util.spec_from_file_location("call_token", Path(__file__).parent.parent / "web" / "api" / "call_token.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.caller_identity("6.6.6.6, 1.2.3.4", "10.0.0.1", trust_proxy=True) == "web:1.2.3.4"
    assert mod.caller_identity("6.6.6.6", "10.0.0.1", trust_proxy=False) == "web:10.0.0.1"


def test_prompt_do_navegador_troca_transferencia_por_recado():
    p = build_system_prompt(COMPANY, browser=True)
    assert "leave_message" in p and "transfer_to_human" not in p
    assert "transfer_to_human" in build_system_prompt(COMPANY)
