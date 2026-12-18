"""The closed tool set the model sees. Nothing here takes a contact or deal id from the model."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from pydantic import BaseModel, Field, ValidationError

from .session import CallSession, LeadFields


class NoArgs(BaseModel):
    pass


class DraftArg(BaseModel):
    draft_id: str = Field(description="O draft_id devolvido pela proposta")


class SlotArg(BaseModel):
    start_iso: str = Field(description="Um dos horários ISO devolvidos por offer_slots")


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: Callable[[CallSession, BaseModel], Awaitable[str] | str]


TOOLS = [
    ToolSpec("lookup_caller", "Consulta no CRM o número de quem ligou. Chame uma vez, no início.", NoArgs,
             lambda s, a: s.lookup_caller()),
    ToolSpec("propose_lead", "Monta o rascunho dos dados do cliente para ele confirmar. Não grava nada.",
             LeadFields, lambda s, a: s.propose_lead(a)),
    ToolSpec("commit_lead", "Grava no CRM o rascunho que o cliente acabou de confirmar.", DraftArg,
             lambda s, a: s.commit_lead(a.draft_id)),
    ToolSpec("offer_slots", "Busca horários livres para a reunião (só para lead qualificado e gravado).", NoArgs,
             lambda s, a: s.offer_slots()),
    ToolSpec("propose_meeting", "Monta o rascunho da reunião num horário oferecido, para o cliente confirmar.",
             SlotArg, lambda s, a: s.propose_meeting(a.start_iso)),
    ToolSpec("commit_meeting", "Marca a reunião que o cliente acabou de confirmar.", DraftArg,
             lambda s, a: s.commit_meeting(a.draft_id)),
]
BY_NAME = {t.name: t for t in TOOLS}


async def run_tool(session: CallSession, name: str, args: dict) -> str:
    """Runs one tool call; every failure comes back as text for the model, never as an exception."""
    spec = BY_NAME.get(name)
    if spec is None:
        return f"Ferramenta desconhecida: {name}."
    try:
        parsed = spec.input_model.model_validate(args or {})
    except ValidationError as e:
        return f"Argumentos inválidos para {name}: {e.errors()[0]['loc']} {e.errors()[0]['msg']}"
    out = spec.handler(session, parsed)
    return await out if not isinstance(out, str) else out
