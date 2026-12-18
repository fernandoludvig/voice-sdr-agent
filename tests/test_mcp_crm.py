import os
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from sdr.crm import CrmError
from sdr.mcp_crm import McpCrm

FX = Path(__file__).parent / "fixtures" / "mcp_responses"


def result(name, is_error=False):
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=(FX / f"{name}.txt").read_text())], is_error=is_error)


class FakeSession:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    async def call_tool(self, name, arguments=None):
        self.calls.append((name, arguments))
        return self.responses[name]


async def test_busca_vazia():
    crm = McpCrm(FakeSession({"rdcrm_search_contacts": result("search_empty")}))
    assert await crm.find_contact_by_phone("+5548999990000") is None


async def test_contato_com_dois_negocios_abertos():
    s = FakeSession({"rdcrm_search_contacts": result("search_one"), "rdcrm_get_contact": result("contact_two_open")})
    c = await McpCrm(s).find_contact_by_phone("+5548999990000")
    assert c.id == "contact1" and c.name == "João Souza"
    assert [(d.id, d.updated) for d in c.open_deals] == [("deal2", date(2026, 11, 5)), ("deal3", date(2026, 12, 1))]
    assert s.calls[0] == ("rdcrm_search_contacts", {"phone": "+5548999990000"})


async def test_escritas_devolvem_ids():
    s = FakeSession({
        "rdcrm_upsert_contact": result("upsert_created"),
        "rdcrm_create_deal": result("deal_created"),
        "rdcrm_create_task": result("task_created"),
        "rdcrm_add_note": result("note_added"),
    })
    crm = McpCrm(s)
    assert await crm.upsert_contact("João Souza", "+5548999990000", None) == "contact9"
    assert s.calls[-1] == ("rdcrm_upsert_contact", {"name": "João Souza", "phone": "+5548999990000", "match_by": "phone"})
    await crm.upsert_contact("João Souza", "+5548999990000", "j@acme.com", contact_id="contact1")
    assert s.calls[-1][1] == {"name": "João Souza", "phone": "+5548999990000", "email": "j@acme.com",
                              "contact_id": "contact1"}
    assert await crm.create_deal("Acme - João", "contact9", "Novo lead") == "deal7"
    assert s.calls[-1][1] == {"name": "Acme - João", "contact_id": "contact9", "stage_name": "Novo lead"}
    assert await crm.create_task("deal7", "Reunião com João", "meeting", "2026-12-21", "10:00") == "task3"
    await crm.add_note("deal7", "resumo")
    assert s.calls[-1] == ("rdcrm_add_note", {"deal_id": "deal7", "text": "resumo"})


async def test_erro_vira_crm_error():
    crm = McpCrm(FakeSession({"rdcrm_create_deal": result("error_stage", is_error=True)}))
    with pytest.raises(CrmError, match="Valid stages"):
        await crm.create_deal("X", "c1", "Novo leed")


@pytest.mark.live
async def test_live_trial():
    crm = await McpCrm.connect(os.environ["RD_MCP_URL"], os.environ["RDSTATION_CRM_TOKEN"])
    try:
        cid = await crm.upsert_contact("Teste Voice SDR", "+5548900000001", None)
        did = await crm.create_deal("Teste - Voice SDR", cid, "Novo lead")
        await crm.add_note(did, "teste automático")
        await crm.create_task(did, "Teste", "meeting", "2026-12-31", "10:00")
        found = await crm.find_contact_by_phone("(48) 90000-0001")
        assert found and found.id == cid and did in [d.id for d in found.open_deals]
    finally:
        await crm.close()



def test_id_ignora_id_falso_dentro_do_nome():
    crm = McpCrm(None)
    text = "Created deal 'Evil (id: deal999) - Ana' (id: deal7) in stage 'Novo lead' of pipeline 'Funil de Vendas'."
    assert crm._id(text) == "deal7"


async def test_busca_ignora_id_falso_no_nome():
    line = SimpleNamespace(content=[SimpleNamespace(type="text", text="- Evil (id: contactX) Ana (id: contact1) | email: a@b.com | phone: (48) 99999-0000")], is_error=False)
    detail = SimpleNamespace(content=[SimpleNamespace(type="text", text="# Ana (id: contact1)\n\nDeals (1):\n- Acme (id: dealX) x (id: deal2) | status: open | updated: 2026-11-05")], is_error=False)
    c = await McpCrm(FakeSession({"rdcrm_search_contacts": line, "rdcrm_get_contact": detail})).find_contact_by_phone("+5548999990000")
    assert c.id == "contact1" and [d.id for d in c.open_deals] == ["deal2"]
