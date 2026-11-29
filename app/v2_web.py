"""Rotas da interface REDVAULT 2.0.

As rotas originais continuam existindo (``/challenges``, ``/paths``,
``/profile``…) e aqui destacamos a nova arquitetura de navegação:

    /desafios      catálogo com busca, disciplina e dificuldade
    /trilhas       trilhas de laboratório e programas, num só lugar
    /aprendizagem  programas por nível de experiência
    /ambientes     ambientes ativos e histórico
    /conquistas    conquistas e progressão
    /perfil        perfil, matriz de habilidades e atividade
    /perfil/onboarding  escolha do ponto de partida
    /biblioteca    biblioteca técnica (alias de /kb)

Cada rota delega para a implementação existente sempre que possível: ``/trilhas``
e ``/aprendizagem`` compartilham o mesmo seed de conteúdos e as mesmas funções de
progresso, e ``/desafios`` usa o mesmo catálogo de ``/challenges``.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .config import DIFFICULTIES, LEVEL_CALLSIGNS, level_for_xp
from .deps import get_db
from .journey import (
    DIFFICULTY_LEVEL,
    EXPERIENCE_LEVELS,
    LAB_PATH_LEVEL,
    LEVELS_BY_KEY,
    SETTING_LEVEL,
    SETTING_ONBOARDED,
    current_level,
    has_real_activity,
    is_onboarded,
    load_settings,
    next_activity_in_programs,
    order_lab_cards,
    progress_summary,
    recommend_labs,
    save_setting,
)
from .models import (
    Achievement,
    Activity,
    Category,
    Challenge,
    FlagSubmission,
    Path,
    PathChallenge,
    Progress,
    UserAchievement,
)
from .reviews import latest_completion
from .security import check_csrf, current_user
from .services.progress import path_progress, stats_for, xp_total
from .skills import strongest_tracks, skill_matrix, track_filter_slugs, track_program, tracks_without_practice
from .catalog import catalog as _catalog
from .web import flash_redirect, render

router = APIRouter()

STATE_FILTERS = {"all": "Todos", "unsolved": "Não resolvidos", "progress": "Em andamento", "solved": "Resolvidos"}
LEVEL_LABELS = {level.key: level.name for level in EXPERIENCE_LEVELS}
TIER_LABELS = {
    "new-recruit": "Fundação",
    "field-operator": "Intermediário",
    "specialist": "Avançado",
    "elite-operator": "Especialista",
}


def _user_or_redirect(request: Request, db: Session, next_url: str):
    user = current_user(request, db)
    if user is None:
        return None, RedirectResponse(f"/login?next={next_url}", status_code=303)
    return user, None


def _skill_label(challenges: list, slugs: str) -> str:
    """Nome do eixo de habilidade quando o filtro veio da matriz de habilidades."""
    if not slugs:
        return ""
    from .skills import TRACKS_BY_SLUG, track_for_challenge

    primary = {track_for_challenge(challenge) for challenge in challenges}
    if len(primary) == 1:
        slug = next(iter(primary))
        if slug in TRACKS_BY_SLUG:
            return TRACKS_BY_SLUG[slug].name
    return "Habilidade selecionada"


def operator_context(db: Session, user) -> dict:
    """Everything the progress screens share: level, settings and stats."""
    settings = load_settings(db, user.id)
    xp = xp_total(db, user.id)
    level = current_level(user.id, settings, xp)
    return {"settings": settings, "xp": xp, "experience": level}


# ---------------------------------------------------------------------------
# Onboarding
# ---------------------------------------------------------------------------

@router.get("/bem-vindo", response_class=HTMLResponse)
async def onboarding(request: Request, refazer: int = 0, db: Session = Depends(get_db)):
    user, redirect = _user_or_redirect(request, db, "/bem-vindo")
    if redirect:
        return redirect
    ctx = operator_context(db, user)
    challenges = db.scalars(
        select(Challenge)
        .options(selectinload(Challenge.category), selectinload(Challenge.flags))
        .where(Challenge.status == "published")
    ).all()
    progress_rows = db.scalars(select(Progress).where(Progress.user_id == user.id)).all()
    summary = progress_summary(progress_rows)
    level_rows = []
    for level in EXPERIENCE_LEVELS:
        starters = [
            challenge
            for challenge in challenges
            if DIFFICULTY_LEVEL.get(challenge.difficulty) == level.key and challenge.kind == "challenge"
        ]
        starters.sort(key=lambda c: (DIFFICULTIES.index(c.difficulty), c.sort_order))
        level_rows.append(
            {
                "level": level,
                "current": level.key == ctx["experience"].key,
                "starters": starters[:3],
                "total": sum(1 for c in challenges if DIFFICULTY_LEVEL.get(c.difficulty) == level.key),
            }
        )
    done = is_onboarded(ctx["settings"]) and not refazer
    return render(
        request, db, "onboarding.html", user, "onboarding",
        levels=level_rows, current=ctx["experience"], summary=summary,
        finished=done, xp=ctx["xp"],
    )


@router.post("/bem-vindo")
async def onboarding_submit(request: Request, db: Session = Depends(get_db)):
    user, redirect = _user_or_redirect(request, db, "/bem-vindo")
    if redirect:
        return redirect
    form = await request.form()
    check_csrf(request, str(form.get("_csrf", "")))
    level_key = str(form.get("level", ""))
    if level_key not in LEVELS_BY_KEY:
        return flash_redirect("/bem-vindo", "Escolha um dos quatro níveis para começar.", kind="warn")
    save_setting(db, user.id, SETTING_LEVEL, level_key)
    save_setting(db, user.id, SETTING_ONBOARDED, "1")
    level = LEVELS_BY_KEY[level_key]
    return flash_redirect(
        "/perfil#recomendacoes",
        f"Nível definido: {level.name}. As recomendações agora partem daqui.",
    )


# ---------------------------------------------------------------------------
# Aprendizagem
# ---------------------------------------------------------------------------

@router.get("/aprendizagem", response_class=HTMLResponse)
async def learning_index(request: Request, nivel: str = "", db: Session = Depends(get_db)):
    user, redirect = _user_or_redirect(request, db, "/aprendizagem")
    if redirect:
        return redirect
    from .lp_progress import compute_path_progress, load_paths, progress_map

    ctx = operator_context(db, user)
    programs = load_paths(db)
    rows = []
    for program in programs:
        pmap = progress_map(db, user.id, program)
        pp = compute_path_progress(program, pmap)
        rows.append({"path": program, "pp": pp})
    level = LEVELS_BY_KEY.get(nivel, ctx["experience"])
    if nivel and nivel not in LEVELS_BY_KEY:
        return flash_redirect("/aprendizagem", "Nível desconhecido.", kind="warn")

    path_cards = []
    for path in db.scalars(select(Path).order_by(Path.sort_order)).all():
        prog = path_progress(db, user, path)
        path_cards.append({"path": path, "progress": prog, "levels": tuple(path.levels or LAB_PATH_LEVEL.get(path.slug, ()))})
    path_cards = order_lab_cards(path_cards)

    level_programs = [row for row in rows if row["path"].slug in level.paths]
    level_paths = [card for card in path_cards if level.key in card["levels"]]
    completed_programs = sum(1 for row in rows if row["pp"].completed_all)
    return render(
        request, db, "aprendizagem.html", user, "aprendizagem",
        levels=EXPERIENCE_LEVELS, current=ctx["experience"], selected=level,
        programs=level_programs, all_programs=rows, path_cards=level_paths,
        all_path_cards=path_cards, completed_programs=completed_programs,
        tier_labels=TIER_LABELS,
    )


# ---------------------------------------------------------------------------
# Trilhas (laboratório + programas)
# ---------------------------------------------------------------------------

@router.get("/trilhas", response_class=HTMLResponse)
async def tracks_index(request: Request, db: Session = Depends(get_db)):
    user, redirect = _user_or_redirect(request, db, "/trilhas")
    if redirect:
        return redirect
    from .lp_progress import compute_path_progress, load_paths, progress_map

    path_cards = []
    for path in db.scalars(select(Path).order_by(Path.sort_order)).all():
        prog = path_progress(db, user, path)
        path_cards.append({"path": path, "progress": prog, "levels": tuple(path.levels or LAB_PATH_LEVEL.get(path.slug, ()))})
    path_cards = order_lab_cards(path_cards)
    programs = []
    for program in load_paths(db):
        pmap = progress_map(db, user.id, program)
        programs.append({"path": program, "pp": compute_path_progress(program, pmap)})
    ctx = operator_context(db, user)
    total_labs = sum(card["progress"]["total"] for card in path_cards)
    return render(
        request, db, "trilhas.html", user, "trilhas",
        path_cards=path_cards, programs=programs, levels=EXPERIENCE_LEVELS,
        level_labels=LEVEL_LABELS, current=ctx["experience"], total_labs=total_labs,
        program_modules={card["path"].slug: len(card["path"].modules) for card in programs},
    )


# ---------------------------------------------------------------------------
# Desafios
# ---------------------------------------------------------------------------

@router.get("/desafios", response_class=HTMLResponse)
async def labs_index(
    request: Request,
    q: str = "",
    disciplina: str = "",
    dificuldade: str = "",
    estado: str = "all",
    tipo: str = "",
    nivel: str = "",
    slugs: str = "",
    db: Session = Depends(get_db),
):
    user, redirect = _user_or_redirect(request, db, "/desafios")
    if redirect:
        return redirect
    challenges, progress_map, solved = _catalog(db, user, kind="challenges")
    if dificuldade and dificuldade not in DIFFICULTIES:
        dificuldade = ""
    if estado not in STATE_FILTERS:
        estado = "all"
    needle = q.strip().lower()
    slug_filter = {value for value in slugs.split(",") if value} if slugs else set()
    filtered = []
    for challenge in challenges:
        progress = progress_map.get(challenge.id)
        completed = bool(progress and progress.status == "completed")
        if slug_filter and challenge.slug not in slug_filter:
            continue
        if disciplina and not (challenge.category and challenge.category.slug == disciplina):
            continue
        if dificuldade and challenge.difficulty != dificuldade:
            continue
        if nivel and DIFFICULTY_LEVEL.get(challenge.difficulty) != nivel:
            continue
        if tipo and tipo not in {str(t) for t in (challenge.tags or [])}:
            continue
        if estado == "solved" and not completed:
            continue
        if estado == "unsolved" and completed:
            continue
        if estado == "progress" and not (progress and progress.status == "in_progress" and not completed):
            continue
        if needle:
            haystack = " ".join(
                [challenge.title, challenge.codename, challenge.summary, " ".join(challenge.tags or []), " ".join(challenge.tech or [])]
            ).lower()
            if needle not in haystack:
                continue
        filtered.append(challenge)
    filtered.sort(key=lambda c: (DIFFICULTIES.index(c.difficulty), c.sort_order, c.title))
    categories = db.scalars(select(Category).order_by(Category.sort_order)).all()
    category_counts = {c.slug: len([x for x in challenges if x.category_id == c.id]) for c in categories}
    completed_count = sum(1 for c in challenges if progress_map.get(c.id) and progress_map[c.id].status == "completed")
    in_progress_count = sum(
        1 for c in challenges
        if progress_map.get(c.id) and progress_map[c.id].status == "in_progress" and progress_map[c.id].status != "completed"
    )
    tag_counts: dict[str, int] = {}
    for challenge in challenges:
        for tag in challenge.tags or []:
            tag_counts[str(tag)] = tag_counts.get(str(tag), 0) + 1
    top_tags = sorted(tag_counts.items(), key=lambda item: (-item[1], item[0]))[:14]
    return render(
        request, db, "desafios.html", user, "desafios",
        challenges=filtered, categories=categories, category_counts=category_counts,
        progress_map=progress_map, solved=solved,
        completed_count=completed_count, in_progress_count=in_progress_count,
        total_count=len(challenges), top_tags=top_tags,
        difficulty_levels=DIFFICULTY_LEVEL, level_labels=LEVEL_LABELS,
        filters={"q": q, "disciplina": disciplina, "dificuldade": dificuldade, "estado": estado, "tipo": tipo, "nivel": nivel, "slugs": slugs},
        skill_label=_skill_label(filtered, slugs),
    )


__all__ = ["router", "operator_context", "LEVEL_LABELS"]

# ---------------------------------------------------------------------------
# Conquistas
# ---------------------------------------------------------------------------

@router.get("/conquistas", response_class=HTMLResponse)
async def achievements_page(request: Request, db: Session = Depends(get_db)):
    user, redirect = _user_or_redirect(request, db, "/conquistas")
    if redirect:
        return redirect
    ctx = operator_context(db, user)
    stats = stats_for(db, user)
    achievements = db.scalars(select(Achievement).order_by(Achievement.sort_order)).all()
    owned = {
        ua.achievement_id: ua
        for ua in db.scalars(select(UserAchievement).where(UserAchievement.user_id == user.id)).all()
    }
    unlocked = [a for a in achievements if a.id in owned]
    locked = [a for a in achievements if a.id not in owned and not a.hidden]
    hidden_locked = [a for a in achievements if a.id not in owned and a.hidden]
    bonus = sum(a.xp_bonus for a in unlocked)
    from .config import LEVELS

    level_rows = []
    for index, (floor, title, description) in enumerate(LEVELS):
        next_floor = LEVELS[index + 1][0] if index + 1 < len(LEVELS) else None
        callsign = LEVEL_CALLSIGNS.get(index + 1, LEVEL_CALLSIGNS[1])[0]
        level_rows.append(
            {
                "level": index + 1,
                "title": title,
                "description": description,
                "floor": floor,
                "next_floor": next_floor,
                "callsign": callsign,
                "reached": ctx["xp"] >= floor,
                "current": stats["level"] == index + 1,
            }
        )
    recent = db.scalars(
        select(Activity)
        .where(Activity.user_id == user.id, Activity.kind == "achievement")
        .order_by(Activity.created_at.desc())
        .limit(6)
    ).all()
    return render(
        request, db, "conquistas.html", user, "conquistas",
        achievements=achievements, unlocked=unlocked, locked=locked,
        hidden_locked=hidden_locked, owned=owned, bonus=bonus,
        stats=stats, levels=level_rows, xp=ctx["xp"], recent=recent,
        experience=ctx["experience"],
    )


# ---------------------------------------------------------------------------
# Perfil
# ---------------------------------------------------------------------------

@router.get("/perfil", response_class=HTMLResponse)
async def profile_page(request: Request, db: Session = Depends(get_db)):
    user, redirect = _user_or_redirect(request, db, "/perfil")
    if redirect:
        return redirect
    from .lp_progress import compute_path_progress, load_paths, progress_map

    ctx = operator_context(db, user)
    settings = ctx["settings"]
    stats = stats_for(db, user)
    challenges = db.scalars(
        select(Challenge).options(selectinload(Challenge.category)).where(Challenge.status == "published")
    ).all()
    progress_rows = db.scalars(select(Progress).where(Progress.user_id == user.id)).all()
    matrix = skill_matrix(challenges, progress_rows)
    streak = strongest_tracks(matrix, limit=3)
    gaps = tracks_without_practice(matrix)
    any_activity = has_real_activity(progress_rows, db, user.id)
    resume, next_steps = recommend_labs(challenges, progress_rows, ctx["experience"], has_activity=any_activity)
    program_steps = next_activity_in_programs(db, user.id, ctx["experience"])
    achievements = db.scalars(select(Achievement).order_by(Achievement.sort_order)).all()
    owned = {
        ua.achievement_id: ua
        for ua in db.scalars(select(UserAchievement).where(UserAchievement.user_id == user.id)).all()
    }
    submissions = db.execute(
        select(FlagSubmission, Challenge)
        .join(Challenge, Challenge.id == FlagSubmission.challenge_id)
        .where(FlagSubmission.user_id == user.id)
        .order_by(FlagSubmission.created_at.desc())
        .limit(40)
    ).all()
    programs = load_paths(db)
    program_rows = []
    for program in programs:
        pmap = progress_map(db, user.id, program)
        pp = compute_path_progress(program, pmap)
        if pp.started or pp.completed_all:
            program_rows.append({"path": program, "pp": pp})
    path_cards = []
    for path in db.scalars(select(Path).order_by(Path.sort_order)).all():
        prog = path_progress(db, user, path)
        if prog["completed"] or prog["total"]:
            path_cards.append({"path": path, "progress": prog})
    path_cards = order_lab_cards(path_cards)
    recent = db.scalars(
        select(Activity).where(Activity.user_id == user.id).order_by(Activity.created_at.desc()).limit(14)
    ).all()
    last_solved = latest_completion(challenges, progress_rows)
    # "Áreas de interesse" = where the operator actually spent time, derived
    # from completed labs with no extra input.
    category_map = {c.slug: c for c in db.scalars(select(Category)).all()}
    completed_by_category: dict[str, int] = {}
    for row in progress_rows:
        if row.status != "completed":
            continue
        challenge = next((c for c in challenges if c.id == row.challenge_id), None)
        if challenge and challenge.category:
            completed_by_category[challenge.category.slug] = completed_by_category.get(challenge.category.slug, 0) + 1
    interests = [
        {"slug": slug, "name": category_map[slug].name}
        for slug, _ in sorted(completed_by_category.items(), key=lambda item: (-item[1], item[0]))
        if slug in category_map
    ][:5]
    return render(
        request, db, "perfil.html", user, "perfil",
        stats=stats, xp=ctx["xp"], experience=ctx["experience"], settings=settings,
        matrix=matrix, strongest=streak, gaps=gaps, achievements=achievements, owned=owned,
        submissions=submissions, program_rows=program_rows, path_cards=path_cards,
        recent=recent, resume=resume, next_steps=next_steps, program_steps=program_steps,
        last_solved=last_solved, interests=interests,
        skill_filter=lambda slug: track_filter_slugs(slug),
        skill_program=lambda slug: track_program(slug),
    )


@router.get("/perfil/onboarding")
async def profile_onboarding(request: Request):
    return RedirectResponse("/bem-vindo?refazer=1", status_code=303)


# ---------------------------------------------------------------------------
# Ambientes
# ---------------------------------------------------------------------------

@router.get("/biblioteca", response_class=HTMLResponse)
async def library_alias(request: Request, db: Session = Depends(get_db)):
    """Alias pt-BR da biblioteca técnica (a rota canônica continua /kb)."""
    from .kb_views import library_home

    return library_home(request, db, q="", group="", tag="")


@router.get("/biblioteca/payloads", response_class=HTMLResponse)
async def library_payloads_alias(request: Request, db: Session = Depends(get_db)):
    from .kb_views import payload_library

    return payload_library(request, db, q="", language="", technique="", page=1)


@router.get("/biblioteca/fontes", response_class=HTMLResponse)
async def library_sources_alias(request: Request, db: Session = Depends(get_db)):
    from .kb_views import sources_page

    return sources_page(request, db)


@router.get("/ambientes")
async def environments_alias(request: Request, db: Session = Depends(get_db)):
    from .lab_manager import lab_manager
    from .bot import bot_status
    from .config import MAX_ACTIVE_LABS, USE_BWRAP, LAB_BIND, LAB_MAX_LIFETIME, LAB_IDLE_TIMEOUT
    from .models import LabSession

    user, redirect = _user_or_redirect(request, db, "/ambientes")
    if redirect:
        return redirect
    rows = []
    for lab in lab_manager.active_labs():
        if lab.user_id != user.id:
            continue
        challenge = db.get(Challenge, lab.challenge_id)
        row = db.get(LabSession, lab.session_id)
        if challenge:
            rows.append({"lab": lab, "row": row, "challenge": challenge})
    history = db.execute(
        select(LabSession, Challenge)
        .join(Challenge, Challenge.id == LabSession.challenge_id)
        .where(LabSession.user_id == user.id)
        .order_by(LabSession.started_at.desc())
        .limit(24)
    ).all()
    from .lab_manager import lab_url
    return render(
        request, db, "ambientes.html", user, "ambientes",
        active_labs=rows, max_labs=MAX_ACTIVE_LABS, history=history,
        bot=bot_status(), bwrap=USE_BWRAP, lab_bind=LAB_BIND,
        lab_url=lab_url,
        idle_minutes=LAB_IDLE_TIMEOUT // 60, lifetime_hours=max(1, LAB_MAX_LIFETIME // 3600),
    )


__all__ = ["router", "operator_context", "LEVEL_LABELS"]
