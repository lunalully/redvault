"""REDVAULT 2.0 — testes das funcionalidades da modernização.

Cobre o que a camada 2.0 acrescentou e o que não pode regredir:

* nível de experiência e onboarding persistidos;
* recomendações derivadas de progresso real (nunca de página apenas aberta);
* matriz de habilidades calculada só de laboratórios concluídos;
* página de conquistas e escada de níveis;
* catálogo com filtros novos, incluindo o filtro por eixo de habilidade;
* sala do laboratório em 7 etapas, com debrief liberado apenas após conclusão;
* filtro de nível dentro dos programas (universo completo continua acessível);
* rotas antigas continuam funcionando e não vazam valores de flag.

Mesmo contrato de isolamento das outras suítes de plataforma: diretório de dados
temporário, nunca o banco do operador.
"""
from __future__ import annotations

import atexit
import os
import re
import shutil
import tempfile

_TEST_DATA = tempfile.mkdtemp(prefix="redvault-v2-")
os.environ["REDVAULT_DATA"] = _TEST_DATA
os.environ.setdefault("REDVAULT_BOT", "0")
atexit.register(lambda: shutil.rmtree(_TEST_DATA, ignore_errors=True))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.flags import derive_flag  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    Challenge,
    Flag,
    Progress,
    User,
    UserSetting,
)
from app.skills import TRACKS, skill_matrix, track_filter_slugs  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def _csrf(client: TestClient) -> str:
    page = client.get("/settings").text
    match = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
    assert match
    return match.group(1)


@pytest.fixture(scope="module")
def session(client):
    return {"client": client, "csrf": _csrf(client)}


def _text(html: str) -> str:
    body = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S)
    return re.sub(r"<[^>]+>", " ", body)


def _target_flag(slug: str) -> tuple[str, str]:
    """(flag key, derived value) of a lab whose flag is accepted directly."""
    from app.content import discover_manifests

    for manifest in discover_manifests()[0]:
        if manifest["slug"] == slug:
            flag = next(item for item in manifest["flags"] if item.get("required"))
            assert not flag.get("requires_objective"), (
                f"{slug} exige callback de objetivo: use outro alvo no teste de progresso"
            )
            return flag["key"], derive_flag(slug, flag["key"])
    raise AssertionError(f"manifest desconhecido: {slug}")


def _complete_flag(client, csrf: str, slug: str) -> dict:
    key, value = _target_flag(slug)
    response = client.post(
        f"/api/challenges/{slug}/flags",
        headers={"X-CSRF-Token": csrf},
        json={"flag_key": key, "value": value},
    )
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------------------
# Rotas e navegação
# ---------------------------------------------------------------------------

def test_new_routes_render(session):
    client = session["client"]
    for path in ("/desafios", "/trilhas", "/aprendizagem", "/conquistas", "/perfil",
                 "/ambientes", "/bem-vindo", "/aprendizagem?nivel=specialist",
                 "/desafios?nivel=new-recruit&dificuldade=beginner"):
        response = client.get(path)
        assert response.status_code == 200, f"{path}: {response.text[:300]}"


def test_navigation_has_the_new_hierarchy(session):
    html = session["client"].get("/").text
    for href in ('href="/"', 'href="/desafios"', 'href="/trilhas"', 'href="/aprendizagem"',
                 'href="/ambientes"', 'href="/conquistas"', 'href="/perfil"'):
        assert href in html, href
    assert 'id="nav-search"' in html
    assert "Pular para o conteúdo" in html


def test_legacy_routes_keep_working(session):
    """As rotas antigas continuam acessíveis (detalhe) ou redirecionam (lista)."""
    client = session["client"]
    redirects = {
        "/challenges": "/desafios",
        "/machines": "/trilhas",
        "/environments": "/ambientes",
        "/profile": "/perfil",
    }
    for old, new in redirects.items():
        response = client.get(old, follow_redirects=False)
        assert response.status_code in (307, 308, 303), old
        assert response.headers["location"] == new, (old, response.headers.get("location"))
    # /paths é a lista das trilhas de laboratório (compartilhada com /trilhas).
    assert client.get("/paths", follow_redirects=False).status_code == 200
    # Detalhes preservam o caminho antigo.
    assert client.get("/challenges/recon-backup-vault").status_code == 200
    assert client.get("/machines/machine-meridian-bank").status_code == 200
    assert client.get("/paths/web-pentest-fundamentals").status_code == 200


# ---------------------------------------------------------------------------
# Onboarding e nível de experiência
# ---------------------------------------------------------------------------

def test_onboarding_persists_the_level(session):
    client = session["client"]
    csrf = session["csrf"]
    welcome = client.get("/bem-vindo").text
    assert "escolha do ponto de partida" in welcome.lower()
    for level in ("New Recruit", "Field Operator", "Specialist", "Elite Operator"):
        assert level in welcome

    response = client.post("/bem-vindo", data={"_csrf": csrf, "level": "specialist"}, follow_redirects=False)
    assert response.status_code == 303
    with SessionLocal() as db:
        user = db.query(User).one()
        settings = {row.key: row.value for row in db.query(UserSetting).filter_by(user_id=user.id)}
    assert settings["experience_level"] == "specialist"
    assert settings["onboarded_at"]

    page = client.get("/aprendizagem").text
    assert "Specialist" in page
    profile = _text(client.get("/perfil").text)
    assert "Specialist" in profile

    # An unknown level is refused without touching the stored one.
    client.post("/bem-vindo", data={"_csrf": csrf, "level": "wizard"})
    with SessionLocal() as db:
        user = db.query(User).one()
        value = db.query(UserSetting).filter_by(user_id=user.id, key="experience_level").one().value
    assert value == "specialist"


def test_onboarding_requires_csrf(session):
    response = session["client"].post("/bem-vindo", data={"level": "new-recruit"}, follow_redirects=False)
    assert response.status_code == 403


# ---------------------------------------------------------------------------
# Recomendações e progresso real
# ---------------------------------------------------------------------------

def test_fresh_install_recommends_real_targets_and_no_fake_resume(session):
    client = session["client"]
    with SessionLocal() as db:
        for table in (Progress,):
            db.query(table).delete()
        db.commit()
    # Opening a lab page creates a Progress row; that alone is not activity.
    client.get("/lab/recon-backup-vault")
    html = client.get("/").text
    assert "Continuar de onde parou" not in html
    assert "PRISM ARCHIVE" in html  # primer first: identification before exploit
    with SessionLocal() as db:
        rows = db.query(Progress).all()
        assert rows and all(row.status != "completed" for row in rows)


def test_completing_a_lab_feeds_dashboard_and_skills(session):
    client = session["client"]
    csrf = session["csrf"]
    result = _complete_flag(client, csrf, "recon-backup-vault")
    assert result["newly_completed"] is True

    dashboard = _text(client.get("/").text)
    assert "PRISM ARCHIVE" not in dashboard, "alvo concluído não pode voltar como próximo"
    profile = client.get("/perfil").text
    assert "Reconhecimento" in _text(profile)
    with SessionLocal() as db:
        from sqlalchemy.orm import selectinload

        challenges = db.query(Challenge).options(selectinload(Challenge.category)).all()
        rows = db.query(Progress).all()
        matrix = {row.track.slug: row for row in skill_matrix(challenges, rows)}
    assert matrix["recon"].completed >= 1
    assert matrix["recon"].percent > 0
    # A track nobody practiced says so, instead of showing a made-up score.
    assert matrix["hardware"].completed == 0
    assert matrix["hardware"].label == "Sem prática"


def test_skill_filter_returns_only_practiced_track_targets(session):
    client = session["client"]
    slugs = track_filter_slugs("recon")
    assert "recon-backup-vault" in slugs
    response = client.get("/desafios", params={"slugs": slugs})
    assert response.status_code == 200
    listed = set(re.findall(r'<h3 class="lab-title"><a href="/lab/([^"#]+)"', response.text))
    assert listed
    assert listed <= set(slugs.split(","))
    assert "Reconhecimento" in response.text


# ---------------------------------------------------------------------------
# Sala do laboratório e debrief
# ---------------------------------------------------------------------------

def test_lab_room_has_the_seven_steps(session):
    html = session["client"].get("/lab/sqli-login-bypass").text
    for anchor in ("etapa-briefing", "etapa-learn", "etapa-explore", "etapa-execute",
                   "etapa-hints", "etapa-validate", "etapa-debrief"):
        assert f'id="{anchor}"' in html, anchor
    assert "Entenda antes de atacar" in html
    assert 'class="debrief' not in html or "Debrief técnico" in html
    # Locked debrief explains how to open it without printing the answer.
    assert "O debrief fica bloqueado até o alvo ser resolvido." in html


def test_debrief_appears_after_completion(session):
    client = session["client"]
    csrf = session["csrf"]
    _complete_flag(client, csrf, "recon-js-bundle")
    html = client.get("/lab/recon-js-bundle").text
    assert html.count('id="etapa-debrief"') == 1
    assert "O debrief fica bloqueado até o alvo ser resolvido." not in html
    assert "Causa raiz" in html
    assert "Como corrigir" in html
    dashboard = client.get("/").text
    assert "Último aprendizado" in dashboard


# ---------------------------------------------------------------------------
# Conquistas e níveis
# ---------------------------------------------------------------------------

def test_achievements_page_lists_levels_and_unlocked(session):
    page = session["client"].get("/conquistas").text
    assert "Primeiro Sangue" in page
    assert "Os 8 níveis" in page
    # Unlocked at least the first-flag achievement in this suite.
    assert "Conquistadas" in page


# ---------------------------------------------------------------------------
# Programas: filtro de nível
# ---------------------------------------------------------------------------

def test_program_level_filter_and_optional_advanced(session):
    client = session["client"]
    full = client.get("/learning-paths/web-application-pentesting").text
    filtered = client.get("/learning-paths/web-application-pentesting?nivel=avancado").text
    assert "exibir atividades" in full
    # Advanced filter hides (not deletes) the introductory activities.
    assert filtered.count('hidden') >= full.count('hidden')
    assert "[hidden]" not in filtered
    assert "OPCIONAL" in full


# ---------------------------------------------------------------------------
# Segurança: nada de flag em HTML
# ---------------------------------------------------------------------------

def test_no_derived_flag_in_new_pages(session):
    client = session["client"]
    with SessionLocal() as db:
        flags = db.query(Flag).all()
        derived = {derive_flag(flag.challenge.slug, flag.key) for flag in flags}
    for path in ("/", "/desafios", "/trilhas", "/aprendizagem", "/conquistas",
                 "/perfil", "/ambientes", "/bem-vindo", "/lab/recon-js-bundle"):
        html = client.get(path).text
        for value in derived:
            assert value not in html, f"flag derivada vazou em {path}"


def test_track_filter_values_are_real_tracks():
    for track in TRACKS:
        slugs = track_filter_slugs(track.slug)
        if track.cross_cutting:
            continue  # no dedicated lab: the profile shows "em máquinas"
        assert slugs, f"{track.slug} sem laboratórios"
        assert all(slug and " " not in slug for slug in slugs.split(","))