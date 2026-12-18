"""Confirmation gate: nothing reaches the CRM or calendar unless the caller said yes to exactly that draft.

The "yes" is read from the caller's own transcript (fed by the voice/text shell), never from a model argument.
"""

import copy
import re
import unicodedata
import uuid
from dataclasses import dataclass
from typing import Literal

AFFIRMATIVE = ["sim", "isso", "isso mesmo", "certo", "correto", "confirmo", "pode", "pode ser", "exato",
               "perfeito", "beleza", "ok", "ta certo", "fechado"]
BLOCKERS = ["nao", "errado", "errada", "espera", "perai", "corrige", "corrigir", "mas", "na verdade",
            "outro", "outra", "troca", "trocar", "muda", "mudar"]


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " " + re.sub(r"[^a-z0-9]+", " ", text).strip() + " "


def _has(norm: str, phrases: list[str]) -> bool:
    return any(f" {p} " in norm for p in phrases)


def is_affirmative(text: str) -> bool:
    if text.strip().endswith("?"):
        return False  # a question is not a confirmation
    norm = _normalize(text)
    return _has(norm, AFFIRMATIVE) and not _has(norm, BLOCKERS)


class GateRefused(Exception):
    """The write was not confirmed; the message explains why, for the model."""


@dataclass
class Draft:
    id: str
    kind: Literal["lead", "meeting"]
    fields: dict
    turn: int


class ConfirmationGate:
    def __init__(self) -> None:
        self.turn = 0
        self.last_user_text = ""
        self._drafts: dict[str, Draft] = {}
        self._used: set[str] = set()

    def on_user_turn(self, text: str) -> None:
        self.turn += 1
        self.last_user_text = text

    def propose(self, kind: Literal["lead", "meeting"], fields: dict) -> Draft:
        for d in [d for d in self._drafts.values() if d.kind == kind]:
            del self._drafts[d.id]
        draft = Draft(uuid.uuid4().hex[:8], kind, copy.deepcopy(fields), self.turn)
        self._drafts[draft.id] = draft
        return draft

    def commit(self, draft_id: str) -> dict:
        draft = self._drafts.get(draft_id)
        if draft is None or draft_id in self._used:
            raise GateRefused("Rascunho inexistente, substituído ou já usado. Proponha de novo e leia para o cliente.")
        if self.turn != draft.turn + 1:
            raise GateRefused("O cliente ainda não respondeu a este rascunho (ou já passou a vez). Leia o rascunho e espere a resposta.")
        if not is_affirmative(self.last_user_text):
            raise GateRefused("O cliente não confirmou. Pergunte o que precisa corrigir e proponha de novo.")
        self._used.add(draft_id)
        return copy.deepcopy(draft.fields)
