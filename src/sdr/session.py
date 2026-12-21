"""One phone call: the only actions the model can take, the confirmation gate, and the per-call scope.

Contact and deal ids never come from the model: they come from lookup_caller and commit_lead.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from .calendar import Calendar
from .config import Company
from .crm import Crm, CrmError
from .gate import ConfirmationGate, GateRefused

TZ = ZoneInfo("America/Sao_Paulo")
WEEKDAYS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]


class LeadFields(BaseModel):
    name: str = Field(description="Nome completo, como o cliente disse")
    company: str = Field(description="Nome da empresa do cliente")
    email: str | None = Field(None, description="E-mail ditado pelo cliente; null se ele não quis informar")
    alt_phone: str | None = Field(None, description="Outro telefone que o cliente pediu para anotar (vai só para a nota)")
    need: str = Field(description="O que ele quer resolver")
    company_size: str = Field(description="Quantas pessoas trabalham na empresa")
    timeline: str = Field(description="Para quando ele precisa")
    decision_maker: str = Field(description="Quem participa da decisão")
    qualified: bool = Field(description="Se vale marcar reunião com um vendedor")
    reason: str = Field(description="Motivo curto da qualificação")


@dataclass
class Scope:
    contact_id: str | None = None
    deal_id: str | None = None
    deal_name: str | None = None
    lead: dict | None = None
    offered: list[datetime] = field(default_factory=list)


def spell_email(email: str) -> str:
    out = []
    for ch in email:
        out.append({"@": "arroba", ".": "ponto", "-": "hífen", "_": "underline"}.get(ch, ch))
    return " ".join(out)


def spoken_slot(dt: datetime) -> str:
    dt = dt.astimezone(TZ)
    return f"{WEEKDAYS[dt.weekday()]}, {dt:%d/%m} às {dt:%Hh%M}"


class CallSession:
    def __init__(self, crm: Crm, calendar: Calendar, gate: ConfirmationGate, company: Company,
                 caller_phone: str | None, now: Callable[[], datetime]) -> None:
        """caller_phone is the caller ID; None for a browser call, which has none."""
        self.crm, self.calendar, self.gate, self.company = crm, calendar, gate, company
        self.caller_phone, self.now = caller_phone, now
        self.scope = Scope()
        self.writes: list[dict] = []
        self._readback: tuple[str, str] | None = None

    def on_user_turn(self, text: str) -> None:
        self.gate.on_user_turn(text)

    def take_readback(self) -> str | None:
        """The shell speaks this text itself (the model never paraphrases it); speaking it marks the draft read."""
        if self._readback is None:
            return None
        draft_id, text = self._readback
        self._readback = None
        self.gate.mark_read(draft_id)
        return text

    def _write(self, op: str, draft_id: str, values: dict) -> None:
        self.writes.append({"op": op, "draft_id": draft_id, "values": values})

    async def lookup_caller(self) -> str:
        if not self.caller_phone:
            return ("Ligação pelo navegador: não há número de origem. Siga como contato novo e peça um telefone "
                    "para o vendedor retornar (vai em alt_phone).")
        try:
            contact = await self.crm.find_contact_by_phone(self.caller_phone)
        except CrmError as e:
            return f"Não consegui consultar o CRM ({e}). Siga como número novo."
        if contact is None:
            return "Número novo: nenhum cadastro com este telefone."
        self.scope.contact_id = contact.id
        if contact.open_deals:
            deal = max(contact.open_deals, key=lambda d: d.updated)
            self.scope.deal_id, self.scope.deal_name = deal.id, deal.name
            return f"Cliente já cadastrado: {contact.name}. Negócio aberto: {deal.name}."
        return f"Cliente já cadastrado: {contact.name}. Nenhum negócio aberto."

    def propose_lead(self, lead: LeadFields) -> str:
        if self.caller_phone:  # the CRM phone is always the caller ID; another number only goes to the note
            phone = self.caller_phone
            spoken_phone = f"telefone terminado em {' '.join(''.join(filter(str.isdigit, phone))[-4:])}"
        else:  # browser call: no caller ID, so the dictated number, read back digit by digit and confirmed
            phone = lead.alt_phone
            spoken_phone = f"telefone {' '.join(filter(str.isdigit, phone))}" if phone else "sem telefone"
        fields = lead.model_dump() | {"phone": phone}
        if not self.caller_phone:
            fields["alt_phone"] = None  # it became the main phone
        draft = self.gate.propose("lead", fields)
        email = f"e-mail {spell_email(fields['email'])}" if fields["email"] else "sem e-mail"
        self._readback = (draft.id, f"Deixa eu confirmar: {fields['name']}, da empresa {fields['company']}, {email}, "
                                    f"{spoken_phone}. Se estiver tudo certo, responda só sim; se não, me diga o que corrigir.")
        return (f"draft_id={draft.id}. O sistema vai ler os dados para o cliente; não repita. "
                "Só chame commit_lead depois que ele responder.")

    async def commit_lead(self, draft_id: str) -> str:
        try:
            f = self.gate.commit(draft_id)
        except GateRefused as e:
            return f"Não gravado: {e}"
        try:
            contact_id = await self.crm.upsert_contact(f["name"], f["phone"], f["email"], self.scope.contact_id)
            self._write("upsert_contact", draft_id, {k: f[k] for k in ("name", "phone", "email")})
            if self.scope.deal_id and self.scope.contact_id == contact_id:
                deal_id = self.scope.deal_id
            else:
                deal_id = await self.crm.create_deal(f"{f['company']} - {f['name']}", contact_id,
                                                     self.company.first_stage)
                self._write("create_deal", draft_id, {"contact_id": contact_id})
            note = (f"Ligação recebida pelo agente de voz.\nNecessidade: {f['need']}\n"
                    f"Tamanho da empresa: {f['company_size']}\nPrazo: {f['timeline']}\n"
                    f"Decisão: {f['decision_maker']}\n"
                    + (f"Outro telefone informado: {f['alt_phone']}\n" if f.get("alt_phone") else "")
                    + 
                    f"Qualificado: {'sim' if f['qualified'] else 'não'} — {f['reason']}")
            await self.crm.add_note(deal_id, note)
            self._write("add_note", draft_id, {"deal_id": deal_id})
        except CrmError as e:
            return f"Erro no CRM ({e}). Diga ao cliente que um vendedor vai retornar."
        self.scope.contact_id, self.scope.deal_id, self.scope.lead = contact_id, deal_id, f
        nxt = "Ofereça horários com offer_slots." if f["qualified"] else "Não ofereça reunião; agradeça e encerre."
        return f"Dados gravados no CRM. {nxt}"

    async def leave_message(self) -> str:
        """Browser stand-in for a transfer. The note text is fixed: nothing the caller did not confirm reaches the CRM."""
        if not self.scope.deal_id:
            return ("Sem cadastro confirmado nesta ligação. Agradeça, diga que um vendedor não tem como retornar sem os "
                    "dados e ofereça registrar nome e telefone; se ela não quiser, despeça-se.")
        try:
            await self.crm.add_note(self.scope.deal_id, "Pediu para falar com uma pessoa do time de vendas "
                                                        "(ligação pelo navegador, sem transferência).")
        except CrmError as e:
            return f"Erro no CRM ({e}). Diga que um vendedor vai retornar."
        self._write("add_note", "", {"deal_id": self.scope.deal_id})
        return "Recado anotado no negócio. Diga que um vendedor vai retornar pelo telefone confirmado."

    async def offer_slots(self) -> str:
        lead = self.scope.lead
        if lead is None:
            return "Primeiro confirme e grave os dados do cliente (propose_lead → commit_lead)."
        if not lead["qualified"]:
            return "Lead não qualificado: não ofereça reunião."
        try:
            self.scope.offered = await self.calendar.free_slots(self.now())
        except Exception as e:  # calendar outage: say so, keep the call alive
            return f"Agenda indisponível ({type(e).__name__}). Diga que um vendedor vai ligar para combinar."
        if not self.scope.offered:
            return "Sem horários livres nos próximos dias. Diga que um vendedor vai ligar para combinar."
        options = "; ".join(f"{s.isoformat()} ({spoken_slot(s)})" for s in self.scope.offered)
        return f"Horários livres (use o ISO em propose_meeting): {options}"

    def propose_meeting(self, start_iso: str) -> str:
        try:
            start = datetime.fromisoformat(start_iso)
        except ValueError:
            return "Horário em formato inválido. Use um dos ISO devolvidos por offer_slots."
        if start not in self.scope.offered:
            return "Esse horário não está entre os oferecidos. Ofereça só os de offer_slots."
        draft = self.gate.propose("meeting", {"start": start.isoformat()})
        self._readback = (draft.id, f"Então fica a reunião {spoken_slot(start)}, de {self.company.meeting_minutes} "
                                    "minutos com um vendedor. Posso confirmar? Responda só sim ou não.")
        return (f"draft_id={draft.id}. O sistema vai ler o horário para o cliente; não repita. "
                "Só chame commit_meeting depois que ele responder.")

    async def commit_meeting(self, draft_id: str) -> str:
        lead, deal_id = self.scope.lead, self.scope.deal_id
        if lead is None or deal_id is None:
            return "Primeiro confirme e grave os dados do cliente."
        try:
            start = datetime.fromisoformat(self.gate.commit(draft_id)["start"]).astimezone(TZ)
        except GateRefused as e:
            return f"Não marcado: {e}"
        description = "\n".join([f"Cliente: {lead['name']} ({lead['company']})",
                                 f"E-mail: {lead['email'] or '-'}", f"Telefone: {lead['phone']}",
                                 f"Necessidade: {lead['need']}"])
        try:
            await self.calendar.create_event(start, f"{self.company.name} — {lead['name']} ({lead['company']})",
                                             description)
        except Exception as e:  # any calendar API failure must reach the model as text, not end the call
            return f"Não consegui marcar na agenda ({type(e).__name__}). Diga que um vendedor vai ligar para combinar."
        self._write("create_event", draft_id, {"start": start.isoformat()})
        try:
            await self.crm.create_task(deal_id, f"Reunião com {lead['name']}", "meeting",
                                       f"{start:%Y-%m-%d}", f"{start:%H:%M}")
            self._write("create_task", draft_id, {"deal_id": deal_id, "start": start.isoformat()})
        except CrmError as e:
            return f"Evento criado, mas o CRM falhou ({e}). Diga que a reunião está marcada e um vendedor confirma."
        return (f"Reunião marcada para {spoken_slot(start)}. "
                "Diga que o vendedor vai ligar nesse horário. Não prometa convite por e-mail: ele não é enviado.")
