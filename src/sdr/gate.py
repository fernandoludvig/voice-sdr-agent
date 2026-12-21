"""Confirmation gate: nothing reaches the CRM or calendar unless the caller said yes to exactly that draft.

The "yes" is read from the caller's own transcript (fed by the voice/text shell), never from a model argument.
"""

import copy
import re
import unicodedata
import uuid
from dataclasses import dataclass
from typing import Literal

# A yes is made only of these words. Anything else ("sim, só que é com W") is not a yes: a false "no" costs
# one more question, a false "yes" writes wrong data.
AFFIRMATIVE = {"sim", "isso", "certo", "correto", "confirmo", "confirmado", "pode", "exato", "perfeito",
               "beleza", "ok", "fechado", "claro", "positivo", "uhum", "aham"}
FILLER = {"mesmo", "ser", "ta", "esta", "tudo", "e", "ai", "sim", "senhor", "senhora", "certinho", "isso",
          # consent verbs and thanks: "pode gravar, obrigada" is a yes; alone they are not
          "gravar", "marcar", "seguir", "salvar", "registrar", "obrigado", "obrigada", "agora"}


def _tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", text).split()


# English: same rule. A sentence that opens with an auxiliary verb is a question even when the STT drops the "?"
# ("is that right"), so "everything is correct" can be a yes and "is that right" can't.
AFFIRMATIVE_EN = {"yes", "yeah", "yep", "yup", "correct", "right", "sure", "ok", "okay", "confirm", "confirmed",
                  "exactly", "perfect", "absolutely", "definitely", "affirmative"}
FILLER_EN = {"that", "s", "thats", "it", "all", "go", "ahead", "please", "thanks", "thank", "you", "sounds",
             "good", "great", "fine", "save", "book", "alright", "totally", "do", "yes", "is", "everything"}
QUESTION_START = {"en": {"is", "are", "does", "do", "did", "can", "could", "should", "will", "would", "am"}, "pt": set()}
VOCAB = {"pt": (AFFIRMATIVE, FILLER), "en": (AFFIRMATIVE_EN, FILLER_EN)}


def is_affirmative(text: str, lang: str = "pt") -> bool:
    if text.strip().endswith("?"):
        return False  # a question is not a confirmation
    affirmative, filler = VOCAB[lang]
    tokens = _tokens(text)
    if tokens and tokens[0] in QUESTION_START[lang]:
        return False
    return any(t in affirmative for t in tokens) and all(t in affirmative | filler for t in tokens)


class GateRefused(Exception):
    """The write was not confirmed; the message explains why, for the model."""


@dataclass
class Draft:
    id: str
    kind: Literal["lead", "meeting"]
    fields: dict
    turn: int
    read: bool = False


class ConfirmationGate:
    def __init__(self, lang: str = "pt") -> None:
        self.lang = lang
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

    def mark_read(self, draft_id: str) -> None:
        """Called by the shell when it has spoken the draft's readback to the caller."""
        if draft := self._drafts.get(draft_id):
            draft.read = True

    def commit(self, draft_id: str) -> dict:
        draft = self._drafts.get(draft_id)
        if draft is None or draft_id in self._used:
            raise GateRefused("Rascunho inexistente, substituído ou já usado. Proponha de novo e leia para o cliente.")
        if not draft.read:
            raise GateRefused("O rascunho não foi lido para o cliente. Proponha de novo.")
        if self.turn != draft.turn + 1:
            raise GateRefused("A confirmação só vale na resposta logo depois da leitura. Proponha de novo agora "
                              "(mesmos dados, ou corrigidos); o sistema relê. Não peça confirmação com suas palavras.")
        if not is_affirmative(self.last_user_text, self.lang):
            raise GateRefused("A resposta não foi um sim simples. Se a pessoa corrigiu algo, proponha de novo com a "
                              "correção; se concordou, proponha de novo com os mesmos dados. O sistema relê e pede só "
                              "um sim. Não peça confirmação com suas palavras.")
        self._used.add(draft_id)
        return copy.deepcopy(draft.fields)
