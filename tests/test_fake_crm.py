from sdr.config import Settings
from sdr.crm import FakeCrm, make_crm, same_phone


def test_same_phone():
    assert same_phone("+5548999990000", "(48) 99999-0000")
    assert not same_phone("+5548999990000", "(48) 99999-0001")
    assert not same_phone("", "")


async def test_find_contact_by_phone_in_other_format():
    crm = FakeCrm()
    cid = await crm.upsert_contact("João", "(48) 99999-0000", "joao@acme.com")
    deal = await crm.create_deal("Acme - João", cid, "Novo lead")
    found = await crm.find_contact_by_phone("+5548999990000")
    assert found is not None and found.id == cid
    assert [d.id for d in found.open_deals] == [deal]


async def test_upsert_without_email_updates_same_phone():
    crm = FakeCrm()
    a = await crm.upsert_contact("Maria", "+5548988887777", None)
    b = await crm.upsert_contact("Maria Silva", "(48) 98888-7777", None)
    assert a == b
    assert ("upsert_contact", {"name": "Maria Silva", "phone": "(48) 98888-7777", "email": None,
                               "contact_id": None}) in crm.calls


async def test_upsert_por_id_atualiza_esse_contato():
    crm = FakeCrm()
    a = await crm.upsert_contact("Maria", "+5548988887777", None)
    assert await crm.upsert_contact("Maria", "+5548988887777", "m@x.com", contact_id=a) == a
    assert crm.contacts[a]["email"] == "m@x.com"


async def test_upsert_sem_id_casa_so_por_telefone():
    crm = FakeCrm()
    a = await crm.upsert_contact("Maria", "+5548988887777", "m@x.com")
    b = await crm.upsert_contact("Outro", "+5511911112222", "m@x.com")
    assert a != b and crm.contacts[a]["name"] == "Maria"


async def test_unknown_phone_returns_none():
    assert await FakeCrm().find_contact_by_phone("+5511911112222") is None


async def test_make_crm_without_token_is_fake():
    assert isinstance(await make_crm(Settings(rd_token="")), FakeCrm)
