"""Against a real HubSpot account (HUBSPOT_TOKEN). Creates one test contact and deal, checks the phone search
finds it, then moves both to HubSpot's recycle bin.

    uv run pytest -m live tests/test_hubspot_live.py -q
"""

import asyncio
import os
import uuid

import pytest
from dotenv import load_dotenv

from sdr.config import load_company
from sdr.hubspot_crm import HubSpotCrm

load_dotenv()
pytestmark = [pytest.mark.live, pytest.mark.skipif(not os.environ.get("HUBSPOT_TOKEN"), reason="no HUBSPOT_TOKEN")]


async def test_fluxo_completo_e_busca_por_telefone_em_outro_formato():
    crm = HubSpotCrm.connect(os.environ["HUBSPOT_TOKEN"])
    stage = load_company("company.yaml").first_stage
    phone = f"+55489{uuid.uuid4().int % 10**8:08d}"  # random, so reruns don't collide
    national = phone[3:]
    formatted = f"({national[:2]}) {national[2:7]}-{national[7:]}"
    cid = await crm.upsert_contact("Teste Agente de Voz", formatted, None)
    did = None
    try:
        did = await crm.create_deal("Teste - Agente de Voz", cid, stage)
        await crm.add_note(did, "Nota de teste do agente de voz.")
        await crm.create_task(did, "Tarefa de teste", "meeting", "2027-01-05", "10:00")
        found = None
        for _ in range(10):  # HubSpot search indexes new records after "a few moments"
            if found := await crm.find_contact_by_phone(phone):  # E.164 here, formatted when written
                break
            await asyncio.sleep(3)
        assert found is not None and found.id == cid
        assert [d.id for d in found.open_deals] == [did]
        assert await crm.upsert_contact("Teste Agente de Voz", national, None) == cid  # no duplicate
    finally:
        if did:
            await crm._request("DELETE", f"/crm/v3/objects/deals/{did}", None)
        await crm._request("DELETE", f"/crm/v3/objects/contacts/{cid}", None)
