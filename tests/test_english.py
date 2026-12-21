"""English calls: everything the caller hears from code, and what counts as a yes, in English."""

import importlib.util
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from sdr.calendar import FakeCalendar
from sdr.config import load_company
from sdr.crm import FakeCrm
from sdr.gate import ConfirmationGate, is_affirmative
from sdr.i18n import lang_or_default
from sdr.prompt import build_system_prompt, opening_line
from sdr.session import CallSession, LeadFields, spell_email, spoken_slot
from sdr.voice import voice_config

SP = ZoneInfo("America/Sao_Paulo")
COMPANY = load_company(Path(__file__).parent.parent / "company.yaml")
NOW = datetime(2026, 12, 21, 8, tzinfo=SP)
LEAD = dict(name="Ann Smith", company="Acme", email="ann@acme.com", need="stock", company_size="12",
            timeline="January", decision_maker="she", qualified=True, reason="clear pain")


@pytest.mark.parametrize("text", ["yes", "Yes, that's right.", "yeah, go ahead", "correct", "Sure, thanks!",
                                  "yep", "that's correct", "yes please, save it", "okay", "absolutely",
                                  "Yes, everything is correct.", "yes, it is right"])
def test_sim_em_ingles(text):
    assert is_affirmative(text, "en")


@pytest.mark.parametrize("text", ["no", "yes, but the last name is Smyth", "yes, except it's with a Y", "right?",
                                  "not right", "save it with the other email", "wait", "thanks", "",
                                  "yes, the email is different", "sure, change the time",
                                  "is that right", "is everything correct", "does that sound right", "can you confirm"])
def test_nao_e_sim_em_ingles(text):
    assert not is_affirmative(text, "en")


def test_palavras_de_um_idioma_nao_valem_no_outro():
    assert not is_affirmative("sim", "en") and not is_affirmative("yes", "pt")


def call(lang):
    s = CallSession(FakeCrm(today=date(2026, 12, 21)), FakeCalendar(company=COMPANY), ConfirmationGate(lang=lang),
                    COMPANY, None, lambda: NOW, lang=lang)
    s.on_user_turn("hi")
    return s


def test_leitura_dos_dados_em_ingles_soletra_email_e_telefone():
    s = call("en")
    s.propose_lead(LeadFields(**LEAD, alt_phone="48 99999 1234"))
    text = s.take_readback()
    assert text.startswith("Let me confirm: Ann Smith, from Acme,")
    assert "a n n at a c m e dot c o m" in text and "4 8 9 9 9 9 9 1 2 3 4" in text
    assert "just say yes" in text


def test_sem_email_e_sem_telefone_em_ingles():
    s = call("en")
    s.propose_lead(LeadFields(**(LEAD | {"email": None})))
    text = s.take_readback()
    assert "no e-mail" in text and "no phone" in text


def test_horario_em_ingles():
    assert spoken_slot(datetime(2026, 12, 22, 9, 30, tzinfo=SP), "en") == "Tuesday, December 22 at 9:30 AM"
    assert spoken_slot(datetime(2026, 12, 22, 14, 0, tzinfo=SP), "en") == "Tuesday, December 22 at 2:00 PM"
    assert spoken_slot(datetime(2026, 12, 22, 9, 30, tzinfo=SP)) == "terça, 22/12 às 09h30"


def test_leitura_da_reuniao_em_ingles():
    s = call("en")
    s.scope.offered = [datetime(2026, 12, 22, 9, 30, tzinfo=SP)]
    s.propose_meeting(s.scope.offered[0].isoformat())
    assert s.take_readback() == ("So the meeting is Tuesday, December 22 at 9:30 AM, 30 minutes with a salesperson. "
                                 "Shall I book it? Just say yes or no.")


def test_email_soletrado_por_idioma():
    assert spell_email("a.b@c-d.com", "en") == "a dot b at c dash d dot c o m"
    assert spell_email("a.b@c.com") == "a ponto b arroba c ponto c o m"


def test_abertura_e_prompt_em_ingles():
    o = opening_line(COMPANY, "en")
    assert "artificial intelligence" in o and "transcribed" in o
    p = build_system_prompt(COMPANY, browser=True, lang="en")
    assert "inglês" in p and "Fale em português do Brasil" not in p


def test_idioma_desconhecido_vira_portugues():
    assert lang_or_default("en") == "en" and lang_or_default("fr") == "pt" and lang_or_default(None) == "pt"


def test_voz_e_transcricao_por_idioma(monkeypatch):
    monkeypatch.setenv("CARTESIA_VOICE_ID", "voz-pt")
    monkeypatch.setenv("CARTESIA_VOICE_ID_EN", "voz-en")
    assert voice_config("en") == ("en-US", "en", "voz-en")
    assert voice_config("pt") == ("pt-BR", "pt", "voz-pt")


def test_token_leva_o_idioma_validado(monkeypatch):
    for k, v in {"LIVEKIT_API_KEY": "k", "LIVEKIT_API_SECRET": "s" * 32, "LIVEKIT_URL": "wss://x"}.items():
        monkeypatch.setenv(k, v)
    spec = importlib.util.spec_from_file_location("web_index", Path(__file__).parent.parent / "web" / "index.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    from livekit import api

    def attrs(query):
        token = mod.mint("web:1.2.3.4", mod.lang_from_query(query))["token"]
        return api.TokenVerifier("k", "s" * 32).verify(token).attributes
    assert attrs("lang=en") == {"lang": "en"}
    assert attrs("lang=<script>") == {"lang": "pt"} and attrs("") == {"lang": "pt"}


def test_prompt_pede_email_soletrado_nos_dois_idiomas():
    for lang in ("pt", "en"):
        assert "soletrar o e-mail letra por letra" in build_system_prompt(COMPANY, browser=True, lang=lang)
