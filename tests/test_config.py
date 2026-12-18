from pathlib import Path

from sdr.config import Settings, load_company

ROOT = Path(__file__).parent.parent


def test_load_company():
    c = load_company(ROOT / "company.yaml")
    assert c.first_stage == "Novo lead"
    assert [list(q)[0] for q in c.qualification] == ["need", "company_size", "timeline", "decision_maker"]
    assert c.meeting_minutes == 30
    assert c.business_hours == ("09:00", "18:00")
    assert c.daily_usd_cap == 1.00
    assert c.calls_per_caller_per_day == 3


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("RDSTATION_CRM_TOKEN", "")
    monkeypatch.setenv("TRANSFER_NUMBER", "+15550000000")
    s = Settings.from_env()
    assert s.rd_token == ""
    assert s.transfer_number == "+15550000000"
