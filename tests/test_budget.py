from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sdr.budget import Budget
from sdr.i18n import TEXT
from sdr.config import load_company

SP = ZoneInfo("America/Sao_Paulo")
# Fixed rate so 600 s hits the $1 cap whatever company.yaml measures.
COMPANY = load_company(Path(__file__).parent.parent / "company.yaml").model_copy(update={"usd_per_minute": 0.10})


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def test_limite_por_numero():
    b = Budget(COMPANY, Clock(datetime(2026, 12, 21, 10, tzinfo=SP)))
    for _ in range(3):
        assert b.admit("+5548999990000")
        b.record_call("+5548999990000", 10)
    assert not b.admit("+5548999990000")
    assert b.admit("+5548911112222")


def test_teto_em_dolar_recusa_qualquer_numero():
    b = Budget(COMPANY, Clock(datetime(2026, 12, 21, 10, tzinfo=SP)))
    b.record_call("web:1.2.3.4", 600)  # 10 min * 0.10 = 1.00 >= cap
    assert not b.admit("+5548911112222")


def test_virada_do_dia_zera():
    clock = Clock(datetime(2026, 12, 21, 23, 59, tzinfo=SP))
    b = Budget(COMPANY, clock)
    b.record_call("+5548999990000", 600)
    assert not b.admit("+5548999990000")
    clock.now = datetime(2026, 12, 22, 0, 1, tzinfo=SP)
    assert b.admit("+5548999990000")


def test_virada_usa_fuso_de_sao_paulo():
    clock = Clock(datetime(2026, 12, 22, 2, 0, tzinfo=ZoneInfo("UTC")))  # 23:00 em SP, dia 21
    b = Budget(COMPANY, clock)
    b.record_call("x", 600)
    clock.now = datetime(2026, 12, 22, 2, 59, tzinfo=ZoneInfo("UTC"))  # 23:59 em SP, ainda dia 21
    assert not b.admit("y")


def test_call_deadline():
    start = datetime(2026, 12, 21, 10, tzinfo=SP)
    assert Budget(COMPANY, Clock(start)).call_deadline(start) == start + timedelta(seconds=300)


def test_ligacoes_simultaneas_contam():
    b = Budget(COMPANY, Clock(datetime(2026, 12, 21, 10, tzinfo=SP)))
    assert [b.admit("+5548999990000") for _ in range(4)] == [True, True, True, False]


def test_mensagem_fechado():
    assert "não estamos atendendo" in TEXT["pt"]["closed"]
