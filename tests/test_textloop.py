from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from sdr.calendar import FakeCalendar
from sdr.config import load_company
from sdr.crm import FakeCrm
from sdr.gate import ConfirmationGate
from sdr.prompt import build_system_prompt
from sdr.session import CallSession
from sdr.textloop import MAX_TOOL_CALLS_PER_TURN, TextAgent

SP = ZoneInfo("America/Sao_Paulo")
COMPANY = load_company(Path(__file__).parent.parent / "company.yaml")
LEAD = dict(name="Ana Lima", company="Acme", email="ana@acme.com", need="estoque", company_size="12",
            timeline="janeiro", decision_maker="ela", qualified=True, reason="dor clara")


def text(t):
    return SimpleNamespace(type="text", text=t)


def tool(name, args, i):
    return SimpleNamespace(type="tool_use", id=f"t{i}", name=name, input=args)


def resp(*blocks, stop="end_turn"):
    return SimpleNamespace(content=list(blocks), stop_reason=stop)


class ScriptedClient:
    """Each create() pops the next scripted response; a callable gets the request kwargs."""

    def __init__(self, script):
        self.script = list(script)
        self.requests = []
        self.messages = self

    async def create(self, **kw):
        self.requests.append(kw)
        nxt = self.script.pop(0)
        return nxt(kw) if callable(nxt) else nxt


def make(script):
    crm = FakeCrm(today=date(2026, 12, 21))
    s = CallSession(crm, FakeCalendar(company=COMPANY), ConfirmationGate(), COMPANY, "+5548999990000",
                    lambda: datetime(2026, 12, 21, 8, tzinfo=SP))
    client = ScriptedClient(script)
    return TextAgent(s, client, "claude-haiku-5-5", COMPANY), crm, client


def last_tool_result(kw):
    return kw["messages"][-1]["content"][0]["content"]


def test_prompt_tem_regras_da_tese():
    p = build_system_prompt(COMPANY)
    for must in ["inteligência artificial", "propose_lead", "commit_lead", "preço", COMPANY.name,
                 "O que você está buscando resolver hoje?"]:
        assert must in p


async def test_opening_anuncia_ia_e_transcricao():
    agent, _, _ = make([])
    o = await agent.opening()
    assert "inteligência artificial" in o and "transcrita" in o


async def test_proposta_e_confirmacao_em_dois_turnos():
    drafts = {}

    def after_propose(kw):
        drafts["id"] = last_tool_result(kw).split("draft_id=")[1].split(".")[0]
        return resp(text("Ana Lima, da Acme, e-mail a n a arroba... Está certo?"))

    def commit(kw):
        return resp(tool("commit_lead", {"draft_id": drafts["id"]}, 2), stop="tool_use")

    agent, crm, client = make([
        resp(tool("propose_lead", LEAD, 1), stop="tool_use"),
        after_propose,
        commit,
        resp(text("Gravei aqui. Vamos marcar?")),
    ])
    await agent.opening()
    spoken = await agent.reply("Sou a Ana, da Acme, ana@acme.com")
    assert "a n a arroba a c m e ponto c o m" in spoken  # a fala do turno é a leitura do código, não a do modelo
    assert crm.calls == []
    assert "Vamos marcar" in await agent.reply("sim")
    assert [c[0] for c in crm.calls] == ["upsert_contact", "create_deal", "add_note"]
    req = client.requests[0]
    assert req["model"] == "claude-haiku-5-5" and req["output_config"] == {"effort": "low"}
    assert {t["name"] for t in req["tools"]} >= {"propose_lead", "commit_lead", "transfer_to_human", "end_call"}


async def test_limite_de_chamadas_por_turno():
    loop = [resp(tool("offer_slots", {}, i), stop="tool_use") for i in range(10)]
    agent, _, client = make(loop)
    await agent.opening()
    out = await agent.reply("oi")
    assert len(client.requests) == MAX_TOOL_CALLS_PER_TURN
    assert out  # fala algo em vez de travar


async def test_transferencia_e_fim_marcam_flags():
    agent, _, _ = make([
        resp(tool("transfer_to_human", {}, 1), stop="tool_use"),
        resp(text("Vou te passar para um vendedor.")),
    ])
    await agent.opening()
    await agent.reply("quero falar com uma pessoa")
    assert agent.transferred and not agent.ended


async def test_resposta_vazia_pede_de_novo_sem_guardar_turno_vazio():
    agent, _, client = make([resp(), resp(text("Pronto, está marcado."))])
    await agent.opening()
    assert await agent.reply("sim") == "Pronto, está marcado."
    assert all(m["content"] for m in client.requests[-1]["messages"])  # API rejects empty assistant turns


async def test_recusa_do_modelo_vira_fala_segura():
    agent, _, _ = make([resp(stop="refusal")])
    await agent.opening()
    assert "vendedor" in (await agent.reply("...")).lower()
