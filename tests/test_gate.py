import pytest

from sdr.gate import ConfirmationGate, GateRefused, is_affirmative

FIELDS = {"name": "Fernando", "email": "f@acme.com"}


@pytest.mark.parametrize("text", ["sim", "Sim, pode.", "isso mesmo", "tá certo", "pode ser", "Confirmo!", "ok", "exato",
                                  "sim, está tudo certo", "isso aí", "pode sim", "é isso",
                                  # heard in the simulated-lead eval, refused before
                                  "Sim, pode gravar.", "Sim, está tudo certo. Pode gravar, obrigada.",
                                  "pode marcar", "pode seguir", "isso, obrigado", "Sim, agora está certo."])
def test_afirmativos(text):
    assert is_affirmative(text)


@pytest.mark.parametrize(
    "text",
    ["não", "não, o e-mail é outro", "sim, mas o sobrenome é com W", "espera", "na verdade é quinta",
     "hmm", "", "errado", "pode trocar o horário?",
     "sim, o sobrenome é com W", "isso, só que é com W", "pode, coloca com W", "ok, porém o nome é Wagner",
     "certo, faltou o W", "sim, menos o e-mail", "pode ser às 11 então",
     "pode gravar com o outro e-mail", "pode marcar na quinta", "obrigada", "agora", "sim, agora é com W"],
)
def test_nao_afirmativos(text):
    assert not is_affirmative(text)


def proposed():
    g = ConfirmationGate()
    g.on_user_turn("meu nome é Fernando")
    d = g.propose("lead", FIELDS)
    g.mark_read(d.id)
    return g, d


def test_rascunho_nao_lido_nao_confirma():
    g = ConfirmationGate()
    d = g.propose("lead", FIELDS)
    g.on_user_turn("sim")
    with pytest.raises(GateRefused):
        g.commit(d.id)


def test_sim_confirma():
    g, d = proposed()
    g.on_user_turn("sim, pode")
    assert g.commit(d.id) == FIELDS


def test_nao_recusa():
    g, d = proposed()
    g.on_user_turn("não, o e-mail é outro")
    with pytest.raises(GateRefused):
        g.commit(d.id)


def test_sim_com_correcao_nao_confirma():
    g, d = proposed()
    g.on_user_turn("sim, mas o sobrenome é com W")
    with pytest.raises(GateRefused):
        g.commit(d.id)


def test_commit_exige_turno_seguinte():
    g, d = proposed()
    with pytest.raises(GateRefused):
        g.commit(d.id)


def test_draft_expira_apos_um_turno():
    g, d = proposed()
    g.on_user_turn("hmm")
    g.on_user_turn("sim")
    with pytest.raises(GateRefused):
        g.commit(d.id)


def test_commit_unico():
    g, d = proposed()
    g.on_user_turn("sim")
    g.commit(d.id)
    with pytest.raises(GateRefused):
        g.commit(d.id)


def test_novo_propose_invalida_anterior():
    g, d = proposed()
    d2 = g.propose("lead", {**FIELDS, "email": "outro@acme.com"})
    g.mark_read(d2.id)
    g.on_user_turn("sim")
    with pytest.raises(GateRefused):
        g.commit(d.id)
    assert g.commit(d2.id)["email"] == "outro@acme.com"


def test_kinds_independentes():
    g, d = proposed()
    m = g.propose("meeting", {"start": "2026-12-21T10:00"})
    g.mark_read(m.id)
    g.on_user_turn("sim")
    assert g.commit(d.id) == FIELDS
    assert g.commit(m.id) == {"start": "2026-12-21T10:00"}


def test_draft_desconhecido():
    g = ConfirmationGate()
    g.on_user_turn("sim")
    with pytest.raises(GateRefused):
        g.commit("nope")


def test_commit_devolve_copia():
    g, d = proposed()
    g.on_user_turn("sim")
    out = g.commit(d.id)
    out["email"] = "x"
    assert d.fields["email"] == "f@acme.com"
