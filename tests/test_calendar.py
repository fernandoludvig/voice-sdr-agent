from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sdr.calendar import FakeCalendar, GoogleCalendar, compute_slots
from sdr.config import load_company

SP = ZoneInfo("America/Sao_Paulo")
COMPANY = load_company(Path(__file__).parent.parent / "company.yaml")


def at(d, h, m=0):
    return datetime(2026, 12, d, h, m, tzinfo=SP)


def test_sexta_fim_do_dia_vai_para_segunda():
    # 2026-12-18 é sexta
    assert compute_slots(at(18, 17, 45), [], COMPANY) == [at(21, 9), at(21, 9, 30), at(21, 10)]


def test_pula_ocupado():
    slots = compute_slots(at(21, 8), [(at(21, 10), at(21, 11))], COMPANY)
    assert slots == [at(21, 9), at(21, 9, 30), at(21, 11)]  # 10:00 e 10:30 pulados


def test_respeita_antecedencia_e_alinhamento():
    slots = compute_slots(at(21, 9, 10), [], COMPANY)
    assert slots[0] == at(21, 10, 30)  # 9:10 + 60 min = 10:10 -> próximo :00/:30
    assert all(s.minute in (0, 30) for s in slots)


def test_reuniao_cabe_no_expediente():
    slots = compute_slots(at(21, 16, 20), [], COMPANY)
    assert slots[:2] == [at(21, 17, 30), at(22, 9)]  # 17:30 + 30 min = 18:00 cabe; 18:00 não
    assert all(s + timedelta(minutes=30) <= s.replace(hour=18, minute=0) for s in slots)


def test_nunca_mais_que_slots_offered():
    assert len(compute_slots(at(21, 8), [], COMPANY)) == COMPANY.slots_offered


def test_horizonte_todo_ocupado():
    assert compute_slots(at(21, 8), [(at(21, 0), at(31, 0))], COMPANY) == []


async def test_fake_calendar_cria_evento_e_ocupa():
    cal = FakeCalendar(company=COMPANY)
    eid = await cal.create_event(at(21, 9), "Reunião", "desc")
    assert eid and cal.events[0]["start"] == at(21, 9)
    assert at(21, 9) not in await cal.free_slots(at(21, 8))


class FakeService:
    def __init__(self):
        self.inserted = None

    def events(self):
        return self

    def freebusy(self):
        return self

    def insert(self, **kw):
        self.inserted = kw
        return self

    def query(self, body):
        self.query_body = body
        return self

    def execute(self):
        if self.inserted is not None:
            return {"id": "evt1"}
        return {"calendars": {"primary": {"busy": [{"start": "2026-12-21T12:00:00Z", "end": "2026-12-21T13:00:00Z"}]}}}


async def test_google_evento_sem_convidados():
    svc = FakeService()
    eid = await GoogleCalendar(svc, COMPANY).create_event(at(21, 9), "Reunião com Ana", "ana@acme.com")
    assert eid == "evt1"
    assert svc.inserted["sendUpdates"] == "none"
    assert "attendees" not in svc.inserted["body"]
    assert svc.inserted["body"]["description"] == "ana@acme.com"


async def test_google_free_slots_le_ocupados():
    slots = await GoogleCalendar(FakeService(), COMPANY).free_slots(at(21, 8))
    assert at(21, 9) not in slots  # 12:00Z = 09:00 SP ocupado
    assert slots[0] == at(21, 10)
