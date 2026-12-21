"""HubSpotCrm against scripted HubSpot responses (shapes from the CRM v3 docs, not captured from a live account)."""

import pytest

from sdr.crm import CrmError
from sdr.hubspot_crm import HubSpotCrm

PIPELINES = {"results": [{"id": "default", "label": "Sales Pipeline", "stages": [
    {"id": "s-new", "label": "Novo lead", "metadata": {"isClosed": "false"}},
    {"id": "s-won", "label": "Closed won", "metadata": {"isClosed": "true"}},
]}]}


class FakeHubSpot:
    """Answers by (method, path); records every request."""

    def __init__(self, routes: dict):
        self.routes, self.calls = routes, []

    async def __call__(self, method: str, path: str, body: dict | None = None) -> dict:
        self.calls.append((method, path, body))
        out = self.routes.get((method, path))
        if out is None:
            raise AssertionError(f"unexpected {method} {path}")
        if isinstance(out, Exception):
            raise out
        return out


def contact(cid, phone, first="Ana", last="Lima"):
    return {"id": cid, "properties": {"firstname": first, "lastname": last, "phone": phone, "email": None}}


async def test_busca_confere_o_telefone_e_so_devolve_negocios_abertos():
    hs = FakeHubSpot({
        ("POST", "/crm/v3/objects/contacts/search"): {"results": [
            contact("9", "+5548988887777", "Outra", "Pessoa"),  # loose search hit, different phone
            contact("7", "+5548999990000")]},
        ("GET", "/crm/v3/objects/contacts/7?associations=deals"): {
            "id": "7", "associations": {"deals": {"results": [{"id": "d1"}, {"id": "d2"}]}}},
        ("POST", "/crm/v3/objects/deals/batch/read"): {"results": [
            {"id": "d1", "properties": {"dealname": "Moda Ana - Ana Lima", "dealstage": "s-new",
                                        "hs_lastmodifieddate": "2026-12-20T10:00:00.000Z"}},
            {"id": "d2", "properties": {"dealname": "Velho", "dealstage": "s-won",
                                        "hs_lastmodifieddate": "2026-11-01T10:00:00.000Z"}}]},
        ("GET", "/crm/v3/pipelines/deals"): PIPELINES,
    })
    c = await HubSpotCrm(hs).find_contact_by_phone("(48) 99999-0000")
    assert c.id == "7" and c.name == "Ana Lima"
    assert [(d.id, d.name, str(d.updated)) for d in c.open_deals] == [("d1", "Moda Ana - Ana Lima", "2026-12-20")]


async def test_busca_sem_telefone_igual_devolve_none():
    hs = FakeHubSpot({("POST", "/crm/v3/objects/contacts/search"): {
        "results": [contact("9", "+5548988887777")]}})
    assert await HubSpotCrm(hs).find_contact_by_phone("+5548999990000") is None


async def test_contato_novo_grava_telefone_normalizado_e_nome_separado():
    hs = FakeHubSpot({
        ("POST", "/crm/v3/objects/contacts/search"): {"results": []},
        ("POST", "/crm/v3/objects/contacts"): {"id": "11"},
    })
    assert await HubSpotCrm(hs).upsert_contact("Ana Lima Souza", "(48) 99999-0000", "ana@acme.com") == "11"
    assert hs.calls[-1][2] == {"properties": {"firstname": "Ana", "lastname": "Lima Souza",
                                              "phone": "+5548999990000", "email": "ana@acme.com"}}


async def test_contato_do_lookup_e_atualizado_sem_buscar_e_sem_apagar_email():
    hs = FakeHubSpot({("PATCH", "/crm/v3/objects/contacts/7"): {"id": "7"}})
    assert await HubSpotCrm(hs).upsert_contact("Ana", "+5548999990000", None, contact_id="7") == "7"
    assert hs.calls == [("PATCH", "/crm/v3/objects/contacts/7",
                         {"properties": {"firstname": "Ana", "lastname": "", "phone": "+5548999990000"}})]


async def test_telefone_existente_atualiza_aquele_contato():
    hs = FakeHubSpot({
        ("POST", "/crm/v3/objects/contacts/search"): {"results": [contact("7", "+5548999990000")]},
        ("PATCH", "/crm/v3/objects/contacts/7"): {"id": "7"},
    })
    assert await HubSpotCrm(hs).upsert_contact("Ana Lima", "48999990000", None) == "7"


async def test_contato_sem_telefone_nao_busca_e_cria():
    hs = FakeHubSpot({("POST", "/crm/v3/objects/contacts"): {"id": "12"}})
    assert await HubSpotCrm(hs).upsert_contact("Ana Lima", None, None) == "12"
    assert "phone" not in hs.calls[0][2]["properties"]


async def test_negocio_na_etapa_pelo_nome_e_associado_ao_contato():
    hs = FakeHubSpot({("GET", "/crm/v3/pipelines/deals"): PIPELINES,
                      ("POST", "/crm/v3/objects/deals"): {"id": "d9"}})
    assert await HubSpotCrm(hs).create_deal("Moda Ana - Ana Lima", "7", "Novo lead") == "d9"
    body = hs.calls[-1][2]
    assert body["properties"] == {"dealname": "Moda Ana - Ana Lima", "pipeline": "default", "dealstage": "s-new"}
    assert body["associations"] == [{"to": {"id": "7"}, "types": [
        {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 3}]}]


async def test_etapa_inexistente_vira_erro_com_as_etapas_que_existem():
    hs = FakeHubSpot({("GET", "/crm/v3/pipelines/deals"): PIPELINES})
    with pytest.raises(CrmError, match="Novo lead"):
        await HubSpotCrm(hs).create_deal("x", "7", "Etapa que não existe")


async def test_nota_associada_ao_negocio():
    hs = FakeHubSpot({("POST", "/crm/v3/objects/notes"): {"id": "n1"}})
    await HubSpotCrm(hs).add_note("d9", "Qualificado: sim")
    body = hs.calls[0][2]
    assert body["properties"]["hs_note_body"] == "Qualificado: sim" and body["properties"]["hs_timestamp"]
    assert body["associations"][0]["types"][0]["associationTypeId"] == 214


async def test_tarefa_no_horario_de_sao_paulo_associada_ao_negocio():
    hs = FakeHubSpot({("POST", "/crm/v3/objects/tasks"): {"id": "t1"}})
    assert await HubSpotCrm(hs).create_task("d9", "Reunião com Ana", "meeting", "2026-12-21", "14:00") == "t1"
    props = hs.calls[0][2]["properties"]
    assert props["hs_task_type"] == "TODO" and props["hs_task_status"] == "NOT_STARTED"
    assert props["hs_timestamp"] == "2026-12-21T17:00:00Z"  # 14:00 in São Paulo
    assert hs.calls[0][2]["associations"][0]["types"][0]["associationTypeId"] == 216


async def test_erro_da_api_vira_crm_error():
    hs = FakeHubSpot({("POST", "/crm/v3/objects/notes"): CrmError("HubSpot 400: Property values were not valid")})
    with pytest.raises(CrmError):
        await HubSpotCrm(hs).add_note("d9", "x")


async def test_token_do_hubspot_escolhe_o_hubspot_e_sem_tokens_o_crm_falso():
    from sdr.config import Settings
    from sdr.crm import FakeCrm, make_crm

    assert isinstance(await make_crm(Settings(hubspot_token="x", rd_token="y")), HubSpotCrm)
    assert isinstance(await make_crm(Settings()), FakeCrm)
