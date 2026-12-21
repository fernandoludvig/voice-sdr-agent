"""Text shell around a CallSession: the same prompt and tools the voice shell uses, for the CLI and the eval."""

from typing import Any

from .config import Company
from .prompt import build_system_prompt, opening_line
from .session import CallSession
from .tools import TOOLS, run_tool

MAX_TOOL_CALLS_PER_TURN = 6
SAFE_LINE = "Desculpe, não consegui seguir com isso. Um vendedor vai te retornar em breve."
SHELL_TOOLS = {
    "transfer_to_human": "Passa a ligação para uma pessoa do time de vendas.",
    "end_call": "Encerra a ligação depois da despedida.",
}


def tool_definitions() -> list[dict]:
    defs = [{"name": t.name, "description": t.description, "input_schema": t.input_model.model_json_schema()}
            for t in TOOLS]
    defs += [{"name": n, "description": d, "input_schema": {"type": "object", "properties": {}}}
             for n, d in SHELL_TOOLS.items()]
    return defs


class TextAgent:
    def __init__(self, session: CallSession, client: Any, model: str, company: Company) -> None:
        self.session, self.client, self.model, self.company = session, client, model, company
        self.system = build_system_prompt(company)
        self.tools = tool_definitions()
        self.messages: list[dict] = []
        self.ended = False
        self.transferred = False

    async def opening(self) -> str:
        line = opening_line(self.company)
        # The API needs a user turn first; the call itself is that turn.
        self.messages += [{"role": "user", "content": "[ligação atendida]"}, {"role": "assistant", "content": line}]
        return line

    async def reply(self, user_text: str) -> str:
        self.session.on_user_turn(user_text)
        self.messages.append({"role": "user", "content": user_text})
        for _ in range(MAX_TOOL_CALLS_PER_TURN):
            resp = await self.client.messages.create(
                model=self.model, max_tokens=2048, system=self.system, tools=self.tools,
                messages=self.messages, output_config={"effort": "low"},
            )
            if resp.stop_reason == "refusal":
                return SAFE_LINE
            if resp.stop_reason != "tool_use":
                said = " ".join(b.text for b in resp.content if b.type == "text").strip()
                if not said:  # seen after commit_meeting: the model ends the turn silent; ask once more
                    self.messages.append({"role": "user", "content": "[diga ao cliente, em uma frase, o que aconteceu]"})
                    continue
                self.messages.append({"role": "assistant", "content": resp.content})
                return self._spoken(said)
            self.messages.append({"role": "assistant", "content": resp.content})
            results = []
            for block in (b for b in resp.content if b.type == "tool_use"):
                if block.name == "transfer_to_human":
                    self.transferred, out = True, "Transferência iniciada. Avise a pessoa em uma frase."
                elif block.name == "end_call":
                    self.ended, out = True, "Ligação será encerrada após sua última frase."
                else:
                    out = await run_tool(self.session, block.name, block.input)
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": out})
            self.messages.append({"role": "user", "content": results})
        return self._spoken("Só um instante, vou anotar aqui e um vendedor te retorna.")

    def _spoken(self, model_text: str) -> str:
        """A turn that proposed a draft is spoken as the code's readback, so the caller confirms the real draft."""
        readback = self.session.take_readback()
        if readback is None:
            return model_text
        # Keep the history honest: the model sees what was actually said.
        self.messages.append({"role": "user", "content": f"[o sistema leu para o cliente: {readback}]"})
        return readback
