"""HTML application routes."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session, selectinload

from .catalog import catalog
from .config import (
    CATEGORY_META,
    DIFFICULTIES,
    LAB_IDLE_TIMEOUT,
    LAB_MAX_LIFETIME,
    MAX_ACTIVE_LABS,
    SESSION_COOKIE,
    TEMPLATE_DIR,
    USE_BWRAP,
)
from .content import get_article, load_articles, load_json_content, search_articles
from .deps import common_context, get_db, render_markdown
from .lab_manager import lan_share_enabled, lab_manager, lab_url
from .models import (
    Achievement,
    Activity,
    AuthSession,
    Category,
    Challenge,
    FlagSubmission,
    Hint,
    HintUnlock,
    LabSession,
    ObjectiveState,
    Path,
    PathChallenge,
    Progress,
    User,
    UserAchievement,
)
from .security import (
    check_csrf,
    current_user,
    flash_cookie_name,
    get_session,
    local_session,
    set_flash,
)
from .services.progress import (
    path_progress,
    solved_flag_keys,
    stats_for,
    xp_total,
)

templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
router = APIRouter()

def flash_redirect(url: str, message: str, kind: str = "ok", status_code: int = 303) -> RedirectResponse:
    response = RedirectResponse(url, status_code=status_code)
    set_flash(response, [{"message": message, "kind": kind}])
    return response


def render(request: Request, db: Session, template: str, user: User | None, active: str, **context) -> HTMLResponse:
    data = common_context(request, db, user, active)
    data.update(context)
    return templates.TemplateResponse(request=request, name=template, context=data)


def get_challenge(db: Session, slug: str) -> Challenge | None:
    return db.scalar(
        select(Challenge)
        .options(
            selectinload(Challenge.category),
            selectinload(Challenge.flags),
            selectinload(Challenge.hints),
            selectinload(Challenge.solution),
            selectinload(Challenge.references),
        )
        .where(Challenge.slug == slug)
    )


# ---------------------------------------------------------------------------
# Legacy authentication URLs
# ---------------------------------------------------------------------------
# REDVAULT is a single-operator, loopback-only installation, so there is no
# login: every request is served as the local operator. These routes stay only
# so bookmarks and old links land on the dashboard instead of a 404.

@router.get("/login")
async def login_redirect() -> RedirectResponse:
    return RedirectResponse("/", status_code=303)


@router.post("/login")
async def login_submit_redirect() -> RedirectResponse:
    return RedirectResponse("/", status_code=303)


@router.get("/setup")
async def setup_redirect() -> RedirectResponse:
    return RedirectResponse("/", status_code=303)


@router.post("/setup")
async def setup_submit_redirect() -> RedirectResponse:
    return RedirectResponse("/", status_code=303)


@router.post("/logout")
async def logout(request: Request, db: Session = Depends(get_db)) -> RedirectResponse:
    form = await request.form()
    check_csrf(request, str(form.get("_csrf", "")))
    session = get_session(db, request.cookies.get(SESSION_COOKIE))
    if session:
        db.delete(session)
        db.commit()
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)

    stats = stats_for(db, user)
    challenges = db.scalars(
        select(Challenge).options(selectinload(Challenge.category)).where(Challenge.status == "published")
    ).all()
    progress_map = stats["progress_map"]
    recommended = [
        c
        for c in challenges
        if c.kind == "challenge" and c.id not in stats["completed_ids"]
    ]
    recommended.sort(key=lambda c: (DIFFICULTIES.index(c.difficulty), c.sort_order, c.title))
    next_up = recommended[:4]

    paths = db.scalars(select(Path).order_by(Path.sort_order)).all()
    path_cards = []
    for path in paths:
        prog = path_progress(db, user, path)
        if prog["total"]:
            path_cards.append({"path": path, "progress": prog})
    active_path = next((p for p in path_cards if 0 < p["progress"]["completed"] < p["progress"]["total"]), None)
    if not active_path and path_cards:
        active_path = path_cards[0]

    active_labs = []
    for lab in lab_manager.active_labs():
        if lab.user_id != user.id:
            continue
        challenge = db.get(Challenge, lab.challenge_id)
        if challenge:
            active_labs.append({"lab": lab, "challenge": challenge})

    # REDVAULT 2.0 dashboard: level, onboarding and progress-based suggestions.
    from .journey import (
        LAB_PATH_LEVEL,
        active_program_rows,
        current_level,
        has_real_activity,
        is_onboarded,
        load_settings,
        next_activity_in_programs,
        order_lab_cards,
        programs_completed,
        recommend_labs,
    )
    from .reviews import build_debrief, latest_completion
    from .skills import skill_matrix

    settings = load_settings(db, user.id)
    experience = current_level(user.id, settings, stats["xp"])
    progress_rows = list(progress_map.values())
    any_activity = has_real_activity(progress_rows, db, user.id)
    resume, next_steps = recommend_labs(challenges, progress_rows, experience, has_activity=any_activity)
    program_steps = next_activity_in_programs(db, user.id, experience)
    completed_programs = programs_completed(db, user)
    matrix = skill_matrix(challenges, progress_rows)
    last_challenge = latest_completion(challenges, progress_rows)
    last_debrief = None
    if last_challenge is not None:
        last_debrief = build_debrief(last_challenge, last_challenge.hints, last_challenge.solution, last_challenge.references)
    level_paths = [
        card for card in path_cards if experience.key in LAB_PATH_LEVEL.get(card["path"].slug, ())
    ]
    level_paths = order_lab_cards(level_paths)
    path_cards = level_paths
    program_rows = active_program_rows(db, user, experience)

    recent_achievements = db.execute(
        select(Achievement, UserAchievement)
        .join(UserAchievement, UserAchievement.achievement_id == Achievement.id)
        .where(UserAchievement.user_id == user.id)
        .order_by(UserAchievement.unlocked_at.desc())
        .limit(3)
    ).all()

    return render(
        request,
        db,
        "dashboard.html",
        user,
        "dashboard",
        stats=stats,
        recommended=next_up,
        path_cards=path_cards,
        active_path=active_path,
        active_labs=active_labs,
        recent_achievements=recent_achievements,
        progress_map=progress_map,
        experience=experience,
        is_onboarded=is_onboarded(settings),
        resume=resume,
        next_steps=next_steps,
        program_steps=program_steps,
        completed_programs=completed_programs,
        program_rows=program_rows,
        skill_rows=matrix,
        last_debrief=last_debrief,
        last_debrief_challenge=last_challenge,
    )


# ---------------------------------------------------------------------------
# Challenges and machines
# ---------------------------------------------------------------------------

_catalog = catalog  # histórico: o carregador vive em app/catalog.py


@router.get("/challenges", include_in_schema=False)
async def legacy_challenges_redirect() -> RedirectResponse:
    return RedirectResponse("/desafios", status_code=308)


@router.get("/challenges/{slug}", response_class=HTMLResponse)
async def challenge_detail(request: Request, slug: str, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse(f"/login?next=/challenges/{slug}", status_code=303)
    challenge = get_challenge(db, slug)
    if not challenge:
        raise HTTPException(status_code=404, detail="Desafio não encontrado")
    if challenge.kind != "challenge":
        return RedirectResponse(f"/machines/{slug}", status_code=303)
    return _render_item(request, db, user, challenge, "challenges")


@router.get("/machines", response_class=HTMLResponse)
async def machines_index() -> RedirectResponse:
    # The machine catalog moved to /trilhas (machines section); the detail page
    # /machines/<slug> is unchanged.
    return RedirectResponse("/trilhas", status_code=308)


@router.get("/machines/{slug}", response_class=HTMLResponse)
async def machine_detail(request: Request, slug: str, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse(f"/login?next=/machines/{slug}", status_code=303)
    challenge = get_challenge(db, slug)
    if not challenge:
        raise HTTPException(status_code=404, detail="Máquina não encontrada")
    if challenge.kind == "challenge":
        return RedirectResponse(f"/challenges/{slug}", status_code=303)
    return _render_item(request, db, user, challenge, "machines")


def _kb_doc_for(challenge: Challenge):
    """The knowledge-base document backing this challenge, if any."""
    try:
        from .kb_links import document_for_challenge
        from .database import SessionLocal

        with SessionLocal() as kb_db:
            return document_for_challenge(
                kb_db,
                challenge.category.slug if challenge.category else "",
                challenge.tags or [],
                challenge.tech or [],
            )
    except Exception:  # noqa: BLE001 - academy link must never break a lab page
        return None


def _render_item(request: Request, db: Session, user: User, challenge: Challenge, active: str, lab_mode: bool = False):
    progress = db.scalar(select(Progress).where(Progress.user_id == user.id, Progress.challenge_id == challenge.id))
    if not progress:
        progress = Progress(user_id=user.id, challenge_id=challenge.id)
        db.add(progress)
        db.commit()
    unlocked_hints = set(
        db.scalars(
            select(HintUnlock.hint_id)
            .join(Hint, Hint.id == HintUnlock.hint_id)
            .where(HintUnlock.user_id == user.id, Hint.challenge_id == challenge.id)
        ).all()
    )
    solved = solved_flag_keys(db, user.id, challenge.id)
    objective_states = {
        state.flag_key: state
        for state in db.scalars(
            select(ObjectiveState).where(ObjectiveState.user_id == user.id, ObjectiveState.challenge_id == challenge.id)
        ).all()
    }
    latest_lab = lab_manager.active_for(user.id, challenge.id)
    from .reviews import build_debrief, debrief_open

    debrief = build_debrief(challenge, challenge.hints, challenge.solution, challenge.references)
    debrief_ready = debrief_open(progress)
    lab_row = None
    if latest_lab:
        from .models import LabSession

        lab_row = db.get(LabSession, latest_lab.session_id)
    submissions = db.scalars(
        select(FlagSubmission)
        .where(FlagSubmission.user_id == user.id, FlagSubmission.challenge_id == challenge.id)
        .order_by(FlagSubmission.created_at.desc())
        .limit(8)
    ).all()
    all_hints_unlocked = len(unlocked_hints) >= len(challenge.hints)
    required = [f for f in challenge.flags if f.required]
    completed = progress.status == "completed"
    return render(
        request, db, "challenge_detail.html", user, active,
        challenge=challenge, progress=progress, unlocked_hints=unlocked_hints,
        solved_flags=solved, objective_states=objective_states, lab=lab_row,
        lab_url=lab_url(lab_row.port) if lab_row else "",
        lan_share=lan_share_enabled(),
        kb_doc=_kb_doc_for(challenge),
        lab_lifetime_minutes=LAB_MAX_LIFETIME // 60,
        lab_idle_minutes=LAB_IDLE_TIMEOUT // 60,
        submissions=submissions, all_hints_unlocked=all_hints_unlocked,
        required_flags=required, completed=completed,
        remaining_required=[f for f in required if f.key not in solved],
        lab_mode=lab_mode, debrief=debrief, debrief_ready=debrief_ready,
    )


# ---------------------------------------------------------------------------
# Dedicated challenge page (full-screen, no dashboard chrome)
# ---------------------------------------------------------------------------

@router.get("/lab/{slug}", response_class=HTMLResponse)
async def lab_page(request: Request, slug: str, db: Session = Depends(get_db)):
    """Standalone page for one target, the way a TryHackMe room opens.

    Same content and controls as the panel detail view, rendered full screen
    with its own top bar so each challenge feels like a separate room.
    """
    user = current_user(request, db)
    if not user:
        return RedirectResponse(f"/login?next=/lab/{slug}", status_code=303)
    challenge = get_challenge(db, slug)
    if not challenge:
        raise HTTPException(status_code=404, detail="Desafio não encontrado")
    active = "machines" if challenge.kind != "challenge" else "challenges"
    return _render_item(request, db, user, challenge, active, lab_mode=True)


# ---------------------------------------------------------------------------
# Learning paths
# ---------------------------------------------------------------------------

@router.get("/paths", response_class=HTMLResponse)
async def paths_index(request: Request, db: Session = Depends(get_db)):
    # Trilhas de laboratório: o índice novo é /trilhas, onde elas convivem com
    # os programas. Esta página mantém o acesso direto (e os links antigos).
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/login?next=/paths", status_code=303)
    from .journey import order_lab_cards

    cards = [
        {"path": path, "progress": path_progress(db, user, path)}
        for path in db.scalars(select(Path).order_by(Path.sort_order)).all()
    ]
    return render(request, db, "paths.html", user, "paths", cards=order_lab_cards(cards), card_progress=None)


@router.get("/paths/{slug}", response_class=HTMLResponse)
async def path_detail(request: Request, slug: str, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse(f"/login?next=/paths/{slug}", status_code=303)
    path = db.scalar(select(Path).options(selectinload(Path.items).selectinload(PathChallenge.challenge)).where(Path.slug == slug))
    if not path:
        raise HTTPException(status_code=404, detail="Trilha não encontrada")
    progress = path_progress(db, user, path)
    items = []
    progress_rows = {
        p.challenge_id: p for p in db.scalars(select(Progress).where(Progress.user_id == user.id)).all()
    }
    for item in path.items:
        items.append(
            {
                "item": item,
                "challenge": item.challenge,
                "done": item.challenge_id in progress["done_ids"],
                "progress": progress_rows.get(item.challenge_id),
            }
        )
    prereq_paths = []
    if path.prerequisites:
        prereq_paths = db.scalars(select(Path).where(Path.slug.in_(path.prerequisites))).all()
    all_paths = db.scalars(select(Path).order_by(Path.sort_order)).all()
    related = [p for p in all_paths if p.id != path.id][:3]
    return render(
        request, db, "path_detail.html", user, "paths",
        lab_path=path, progress=progress, items=items, prereq_paths=prereq_paths, related=related,
    )


# ---------------------------------------------------------------------------
# Academy
# ---------------------------------------------------------------------------

ACADEMY_CATEGORIES = {
    "recon": "Recon & Discovery",
    "auth": "Authentication",
    "access": "Access Control",
    "sqli": "SQL Injection",
    "xss": "Cross-Site Scripting",
    "server": "Server-Side Attacks",
    "api": "API Security",
    "logic": "Business Logic",
    "upload": "File Upload",
    "client": "Client-Side Security",
    "advanced": "Advanced Web Attacks",
    "chain": "Vulnerability Chaining",
    "methods": "Methodology",
    "tools": "Tooling",
    "reference": "Reference",
}


@router.get("/academy", response_class=HTMLResponse)
async def academy_index(
    request: Request,
    q: str = "",
    category: str = "",
    difficulty: str = "",
    db: Session = Depends(get_db),
):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/login?next=/academy", status_code=303)
    articles = search_articles(q, category, difficulty)
    all_articles = load_articles()
    categories = []
    for key, label in ACADEMY_CATEGORIES.items():
        count = len([a for a in all_articles if a["category"] == key])
        if count:
            categories.append({"key": key, "label": label, "count": count})
    return render(
        request, db, "academy.html", user, "academy",
        articles=articles, categories=categories, filters={"q": q, "category": category, "difficulty": difficulty},
        total=len(all_articles),
    )


@router.get("/academy/tools", response_class=HTMLResponse)
async def tools_index(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/login?next=/academy/tools", status_code=303)
    tools = load_json_content("tools.json", [])
    grouped = {}
    for tool in tools:
        grouped.setdefault(tool.get("category", "Other"), []).append(tool)
    return render(request, db, "tools.html", user, "academy", tools=tools, grouped=grouped)


@router.get("/academy/quick-reference", response_class=HTMLResponse)
async def quick_reference(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/login?next=/academy/quick-reference", status_code=303)
    article = get_article("quick-reference")
    if not article:
        raise HTTPException(status_code=404, detail="Referência rápida não encontrada")
    return render(request, db, "article.html", user, "academy", article=article, related=[])


@router.get("/academy/glossary", response_class=HTMLResponse)
async def glossary(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/login?next=/academy/glossary", status_code=303)
    terms = load_json_content("glossary.json", [])
    grouped = {}
    for term in terms:
        grouped.setdefault(term["term"][0].upper(), []).append(term)
    return render(request, db, "glossary.html", user, "academy", grouped=grouped, terms=terms)


@router.get("/academy/cves", response_class=HTMLResponse)
async def cves(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/login?next=/academy/cves", status_code=303)
    items = load_json_content("cves.json", [])
    return render(request, db, "cves.html", user, "academy", cves=items)


@router.get("/academy/{slug}", response_class=HTMLResponse)
async def academy_article(request: Request, slug: str, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse(f"/login?next=/academy/{slug}", status_code=303)
    article = get_article(slug)
    if not article:
        raise HTTPException(status_code=404, detail="Artigo não encontrado")
    related = [a for a in load_articles() if a["category"] == article["category"] and a["slug"] != slug][:4]
    return render(request, db, "article.html", user, "academy", article=article, related=related)


# ---------------------------------------------------------------------------
# Knowledge base (Academy 2.0)
# ---------------------------------------------------------------------------

from . import kb_views  # noqa: E402

@router.get("/kb", response_class=HTMLResponse)
async def kb_home(request: Request, q: str = "", group: str = "", tag: str = "", db: Session = Depends(get_db)):
    return kb_views.library_home(request, db, q=q, group=group, tag=tag)


@router.get("/kb/c/{slug}", response_class=HTMLResponse)
async def kb_category(slug: str, request: Request, db: Session = Depends(get_db)):
    return kb_views.category_page(request, db, slug)


@router.get("/kb/d/{slug}", response_class=HTMLResponse)
async def kb_document(slug: str, request: Request, db: Session = Depends(get_db)):
    return kb_views.document_page(request, db, slug)


@router.post("/kb/d/{slug}/favorite")
async def kb_favorite(slug: str, request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    check_csrf(request, str(form.get("_csrf", "")))
    return kb_views.toggle_bookmark(request, db, slug)


@router.get("/kb/payloads", response_class=HTMLResponse)
async def kb_payloads(request: Request, q: str = "", language: str = "", technique: str = "", page: int = 1, db: Session = Depends(get_db)):
    return kb_views.payload_library(request, db, q=q, language=language, technique=technique, page=page)


@router.get("/kb/sources", response_class=HTMLResponse)
async def kb_sources(request: Request, db: Session = Depends(get_db)):
    return kb_views.sources_page(request, db)


# ---------------------------------------------------------------------------
# Profile, environments, settings
# ---------------------------------------------------------------------------

@router.get("/profile", response_class=HTMLResponse)
async def profile() -> RedirectResponse:
    # The operator dossier moved to /perfil (skill matrix, recommendations,
    # activity). /profile/export keeps its original path.
    return RedirectResponse("/perfil", status_code=308)


@router.get("/profile/export")
async def export_profile(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    stats = stats_for(db, user)
    progress_rows = db.scalars(
        select(Progress).options(selectinload(Progress.challenge)).where(Progress.user_id == user.id)
    ).all()
    submissions = db.scalars(select(FlagSubmission).where(FlagSubmission.user_id == user.id)).all()
    owned = db.execute(
        select(Achievement.code)
        .join(UserAchievement, UserAchievement.achievement_id == Achievement.id)
        .where(UserAchievement.user_id == user.id)
    ).all()
    payload = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "user": {"username": user.username, "display_name": user.display_name, "created_at": user.created_at.isoformat()},
        "xp": xp_total(db, user.id),
        "progress": [
            {
                "challenge": p.challenge.slug,
                "title": p.challenge.title,
                "status": p.status,
                "hints_used": p.hints_used,
                "xp_awarded": p.xp_awarded,
                "time_spent_seconds": p.time_spent_seconds,
                "completed_at": p.completed_at.isoformat() if p.completed_at else None,
                "notes": p.notes,
            }
            for p in progress_rows
        ],
        "submissions": [
            {"challenge_id": s.challenge_id, "flag_key": s.flag_key, "status": s.status, "created_at": s.created_at.isoformat()}
            for s in submissions
        ],
        "achievements": [row[0] for row in owned],
        "summary": {k: v for k, v in stats.items() if k not in {"progress_map", "completed_ids", "recent_activity", "category_stats", "difficulty_stats", "activity_14d", "mastered_categories", "weakest_categories", "last_activity_at", "last_solve_at"}},
    }
    response = JSONResponse(payload)
    response.headers["Content-Disposition"] = 'attachment; filename="redvault-progress.json"'
    return response


def _lab_view(db: Session) -> dict:
    active = lab_manager.active_labs()
    challenges = {c.id: c for c in db.scalars(select(Challenge)).all()}
    rows = []
    for lab in active:
        row = db.get(LabSession, lab.session_id)
        challenge = challenges.get(lab.challenge_id)
        if challenge:
            rows.append({"lab": lab, "row": row, "challenge": challenge})
    return {"active": rows, "max": MAX_ACTIVE_LABS}


@router.get("/environments", response_class=HTMLResponse)
async def environments() -> RedirectResponse:
    return RedirectResponse("/ambientes", status_code=308)


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/login?next=/settings", status_code=303)
    stats = stats_for(db, user)
    from .journey import current_level, load_settings

    settings = load_settings(db, user.id)
    experience = current_level(user.id, settings, stats["xp"])
    return render(
        request, db, "settings.html", user, "settings",
        stats=stats, settings=settings, experience=experience,
    )


@router.post("/settings/profile")
async def update_profile(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    form = await request.form()
    check_csrf(request, str(form.get("_csrf", "")))
    display_name = str(form.get("display_name", "")).strip()[:80] or user.username
    user.display_name = display_name
    db.commit()
    return flash_redirect("/settings", "Perfil atualizado.", "ok")


@router.post("/settings/session")
async def rotate_session(request: Request, db: Session = Depends(get_db)):
    """Issue a fresh CSRF token and revoke the other browser sessions."""
    user = current_user(request, db)
    form = await request.form()
    check_csrf(request, str(form.get("_csrf", "")))
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    db.commit()
    local_session(db, request)
    return flash_redirect("/settings", "Sessão rotacionada. Os outros navegadores foram desconectados.", "ok")


@router.post("/settings/reset")
async def reset_progress(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    form = await request.form()
    check_csrf(request, str(form.get("_csrf", "")))
    confirm = str(form.get("confirm", "")).strip()
    if confirm != "RESET MY LAB":
        return flash_redirect("/settings", 'Frase de confirmação não confere. Digite "RESET MY LAB".', "error")
    from .models import LabSession

    for row in db.scalars(select(LabSession).where(LabSession.user_id == user.id, LabSession.status.in_(["running", "starting"]))).all():
        lab_manager.stop(db, row, clear_objectives=True)
    for model in (FlagSubmission, HintUnlock, ObjectiveState, Activity, UserAchievement, Progress):
        db.execute(delete(model).where(model.user_id == user.id))
    db.commit()
    return flash_redirect("/", "Todo o progresso pessoal foi apagado. O conteúdo dos labs continua disponível.", "ok")
