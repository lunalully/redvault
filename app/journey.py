"""Níveis de experiência, onboarding e recomendações.

REDVAULT organiza o conteúdo em dois eixos:

* **Programas** (``lp_paths``, 18 trilhas) — currículos com módulos, teoria,
  exercícios, avaliações e projeto final.
* **Trilhas de laboratório** (``paths``, sequências de alvos reais).

Este módulo coloca os dois sob quatro **níveis de experiência** (NEW RECRUIT →
ELITE OPERATOR). O nível apenas orienta: nada é bloqueado, e um operador
experiente pode abrir qualquer laboratório ou programa direto do catálogo.

A recomendação parte do que o operador **já fez** (Progress concluído, flags
aceitas, progresso das trilhas) e nunca inventa atividade. Quando não há
histórico, propõe o onramp de fundamentos.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select

from .models import Challenge, Hint, HintUnlock, Progress, UserSetting


@dataclass(frozen=True)
class ExperienceLevel:
    key: str
    name: str
    tier: str
    tagline: str
    description: str
    # Catalogs: which program slugs (lp_paths) belong to this level.
    paths: tuple[str, ...]
    # Initials of the learning-path modules that form the onramp for this level.
    lab_paths: tuple[str, ...]


EXPERIENCE_LEVELS: tuple[ExperienceLevel, ...] = (
    ExperienceLevel(
        key="new-recruit",
        name="New Recruit",
        tier="NEW RECRUIT",
        tagline="Fundação: rede, Linux, HTTP e terminal antes de qualquer exploit.",
        description=(
            "Para quem nunca usou um terminal. O objetivo não é capturar flag rápido: é "
            "entender o que é um processo, um socket, uma request HTTP e um sistema de arquivos. "
            "O catálogo tem laboratórios de entrada que não exigem nada além de um navegador."
        ),
        paths=("web-application-pentesting", "linux-security"),
        lab_paths=(),
    ),
    ExperienceLevel(
        key="field-operator",
        name="Field Operator",
        tier="FIELD OPERATOR",
        tagline="Intermediário: web, autenticação, SQL injection, XSS e APIs.",
        description=(
            "Você já sabe ler uma request e usar o terminal. O foco vira a superfície de ataque "
            "clássica: controle de acesso, JWT, injeções, XSS e o contrato de uma API. Os alvos "
            "de nível Fácil e Médio do catálogo são exatamente este degrau."
        ),
        paths=("web-application-pentesting", "api-security", "linux-security"),
        lab_paths=("web-pentest-fundamentals", "auth-and-access"),
    ),
    ExperienceLevel(
        key="specialist",
        name="Specialist",
        tier="SPECIALIST",
        tagline="Avançado: exploração encadeada, infraestrutura, boas práticas de reports.",
        description=(
            "Você encadeia falhas: uma enumeração leva a um token, o token abre o banco, o banco "
            "abre o shell. As máquinas completas e as trilhas de infraestrutura, cloud, forense e "
            "malware assumem esse vocabulário."
        ),
        paths=("api-security", "network-pentesting", "cloud-containers", "digital-forensics"),
        lab_paths=("advanced-web", "realistic-web-pentest"),
    ),
    ExperienceLevel(
        key="elite-operator",
        name="Elite Operator",
        tier="ELITE OPERATOR",
        tagline="Especialista: desafios independentes, cadeias longas e máquinas difíceis.",
        description=(
            "Sem briefing de mão na mão. Desafios Insanos, máquinas multietapa e projetos finais "
            "que exigem método próprio, relatório e escolha de hipótese. Serve para quem já trabalha "
            "em segurança ofensiva."
        ),
        paths=("red-team", "binary-exploitation", "reverse-engineering", "applied-crypto"),
        lab_paths=("vulnerability-chaining", "advanced-operator"),
    ),
)

LEVELS_BY_KEY = {level.key: level for level in EXPERIENCE_LEVELS}

# Which lab-path programs (content/paths.json slugs) exist; validated at seed.
DIFFICULTY_LEVEL = {
    "beginner": "new-recruit",
    "easy": "field-operator",
    "medium": "field-operator",
    "hard": "specialist",
    "insane": "elite-operator",
}

XP_LEVEL_MILESTONES = {
    "new-recruit": 0,
    "field-operator": 600,      # levels[1]
    "specialist": 3200,         # "Especialista"
    "elite-operator": 9000,     # "Líder de Red Team"
}

SETTING_LEVEL = "experience_level"
SETTING_ONBOARDED = "onboarded_at"


def current_level(user_id: int, settings: dict[str, str], xp: int) -> ExperienceLevel:
    """The operator's declared level, falling back to XP milestones."""
    declared = settings.get(SETTING_LEVEL, "")
    if declared in LEVELS_BY_KEY:
        return LEVELS_BY_KEY[declared]
    best = EXPERIENCE_LEVELS[0]
    for level in EXPERIENCE_LEVELS:
        if xp >= XP_LEVEL_MILESTONES[level.key]:
            best = level
    return best


def is_onboarded(settings: dict[str, str]) -> bool:
    return bool(settings.get(SETTING_ONBOARDED))


def load_settings(db, user_id: int) -> dict[str, str]:
    from sqlalchemy import select

    rows = db.scalars(select(UserSetting).where(UserSetting.user_id == user_id)).all()
    return {row.key: row.value for row in rows}


def save_setting(db, user_id: int, key: str, value: str) -> None:
    from sqlalchemy import select

    row = db.scalar(select(UserSetting).where(UserSetting.user_id == user_id, UserSetting.key == key))
    if not row:
        row = UserSetting(user_id=user_id, key=key)
        db.add(row)
    row.value = value
    db.commit()


@dataclass
class Recommendation:
    kind: str          # "resume", "next", "level"
    reason: str
    challenge: Challenge | None = None
    program_slug: str = ""
    program_title: str = ""
    activity_url: str = ""
    title: str = ""

    @property
    def url(self) -> str:
        if self.challenge is not None:
            return f"/lab/{self.challenge.slug}"
        return self.activity_url


# Primers that teach the method before the exploit, in the order the platform
# itself uses in content/paths.json > web-pentest-fundamentals.
PRIMER_LABS = (
    "recon-backup-vault",
    "recon-js-bundle",
    "auth-username-enum",
    "access-idor-invoices",
    "sqli-login-bypass",
    "xss-reflected-search",
    "ssrf-image-fetcher",
    "lfi-document-reader",
)


def recommend_labs(
    challenges: list[Challenge],
    progress_rows: list[Progress],
    level: ExperienceLevel,
    has_activity: bool = False,
) -> tuple[dict | None, list[Recommendation]]:
    """Return (resume_item, next_steps) derived only from real progress.

    ``has_activity`` marks an installation that already has a history (flags
    accepted, labs started, hints opened). Without it a *default* ``Progress``
    row — created the first time a lab page is opened — must not be presented
    as "you have something in progress".
    """
    progress_map = {row.challenge_id: row for row in progress_rows}
    in_progress = [
        (row, progress_map.get(row.id))
        for row in challenges
        if progress_map.get(row.id) and progress_map[row.id].status == "in_progress"
    ]
    for challenge, row in list(in_progress):
        if row.hints_used or row.time_spent_seconds or row.attempts or row.notes:
            has_activity = True

    def recency(item):
        row = item[1]
        stamp = row.completed_at or row.started_at
        return stamp.timestamp() if stamp else 0.0

    if not has_activity:
        # Only rows created by actually using a lab count as "in progress".
        in_progress = [
            item for item in in_progress
            if item[1].hints_used or item[1].time_spent_seconds or item[1].attempts or item[1].notes
        ]
    in_progress.sort(key=recency, reverse=True)
    resume = None
    if in_progress:
        challenge, row = in_progress[0]
        resume = {
            "challenge": challenge,
            "progress": row,
            "kind": "resume",
            "reason": "Você abriu este alvo e ainda não concluiu.",
        }

    level_keys = [level.key]
    index = [lvl.key for lvl in EXPERIENCE_LEVELS].index(level.key)
    if index + 1 < len(EXPERIENCE_LEVELS):
        level_keys.append(EXPERIENCE_LEVELS[index + 1].key)
    preferred = {key for key in level_keys}
    pending: list[Challenge] = [
        challenge
        for challenge in challenges
        if not (progress_map.get(challenge.id) and progress_map[challenge.id].status == "completed")
        and challenge.id not in {item[0].id for item in in_progress}
    ]

    def score(challenge: Challenge) -> tuple:
        challenge_level = DIFFICULTY_LEVEL.get(challenge.difficulty, "field-operator")
        same = challenge_level in preferred
        nearby = DIFFICULTY_LEVEL.get(challenge.difficulty) == level_keys[0]
        started = progress_map.get(challenge.id) is not None
        # Never recommend a target two tiers above: it should challenge, not
        # frustrate. Two tiers below is only recommended when nothing else is
        # left at the operator's level.
        ordering = ["new-recruit", "field-operator", "specialist", "elite-operator"]
        distance = abs(ordering.index(challenge_level) - ordering.index(level.key))
        return (0 if nearby else 1, distance, 0 if same else 1, 0 if started else 1, challenge.sort_order, challenge.title)

    pending.sort(key=score)
    # On a fresh installation there is no history to learn from: the first four
    # recommendations follow the primer (web-pentest-fundamentals) order —
    # reconnaissance first — instead of the manifest order.
    if not [row for row in progress_rows if row.status == "completed"] and not in_progress:
        rank = {slug: position for position, slug in enumerate(PRIMER_LABS)}
        pending = sorted(
            pending,
            key=lambda challenge: (0, rank[challenge.slug]) if challenge.slug in rank else (1, score(challenge)),
        )
    next_steps = [
        Recommendation(
            kind="next" if not progress_map.get(challenge.id) else "resume",
            reason=(
                f"Alvo de nível {level.name.lower()} compatível com o seu histórico."
                if DIFFICULTY_LEVEL.get(challenge.difficulty) == level.key
                else "Próximo degrau de dificuldade em relação ao seu nível atual."
            ),
            challenge=challenge,
        )
        for challenge in pending[:4]
    ]
    return resume, next_steps


def next_activity_in_programs(db, user_id: int, level: ExperienceLevel, limit: int = 3) -> list[Recommendation]:
    """The first unfinished required activity of the operator's level programs."""
    from .lp_progress import compute_path_progress, load_path, progress_map

    recs: list[Recommendation] = []
    used_titles: set[str] = set()
    for slug in level.paths:
        path = load_path(db, slug)
        if not path:
            continue
        pmap = progress_map(db, user_id, path)
        pp = compute_path_progress(path, pmap)
        if pp.completed_all:
            continue
        for module in path.modules:
            for unit in module.units:
                for activity in unit.activities:
                    row = pmap.get(activity.id)
                    if not activity.required:
                        continue
                    if row and row.state == "completed":
                        continue
                    label = _activity_label(activity)
                    if label in used_titles:
                        continue
                    used_titles.add(label)
                    recs.append(
                        Recommendation(
                            kind="level",
                            reason=f"{path.title} · {module.title}",
                            program_slug=path.slug,
                            program_title=path.title,
                            activity_url=activity.target_url or f"/learning-paths/{path.slug}#act-{activity.id}",
                            title=label,
                        )
                    )
                    break
                else:
                    continue
                break
            if len(recs) >= limit:
                break
        if len(recs) >= limit:
            break
    return recs[:limit]


def _activity_label(activity) -> str:
    """Short, plain label for an activity (curriculum strings use ``code``)."""
    import re

    return re.sub(r"`([^`]*)`", r"\1", str(activity.title or "Atividade da trilha"))


# Path catalog priority: reconnaissance first (the habit everything else needs),
# then identity, server-side, client-side, and only then the advanced tracks.
LAB_PATH_ORDER = (
    "web-pentest-fundamentals",
    "auth-and-access",
    "server-side-attacks",
    "client-side",
    "business-logic",
    "api-security",
    "advanced-web",
    "vulnerability-chaining",
    "realistic-web-pentest",
    "advanced-operator",
)


# Which experience level a lab path mainly serves.
LAB_PATH_LEVEL = {
    "web-pentest-fundamentals": ("new-recruit", "field-operator"),
    "auth-and-access": ("field-operator", "specialist"),
    "server-side-attacks": ("field-operator", "specialist"),
    "client-side": ("field-operator",),
    "business-logic": ("field-operator",),
    "api-security": ("field-operator",),
    "advanced-web": ("specialist", "elite-operator"),
    "vulnerability-chaining": ("specialist", "elite-operator"),
    "realistic-web-pentest": ("specialist",),
    "advanced-operator": ("elite-operator",),
}


def order_lab_cards(cards: list[dict]) -> list[dict]:
    """Preenche o nível de cada trilha e ordena pedagogicamente os cartões."""

    for card in cards:
        if not card.get("levels"):
            card["levels"] = tuple(LAB_PATH_LEVEL.get(card["path"].slug, ()))

    def rank(card):
        slug = card["path"].slug
        return (LAB_PATH_ORDER.index(slug) if slug in LAB_PATH_ORDER else len(LAB_PATH_ORDER), card["path"].title)

    return sorted(cards, key=rank)


def programs_completed(db, user) -> int:
    """Programs (lp_paths) whose every required activity is completed."""
    from .lp_progress import compute_path_progress, load_paths, progress_map

    total = 0
    for program in load_paths(db):
        pmap = progress_map(db, user.id, program)
        if compute_path_progress(program, pmap).completed_all:
            total += 1
    return total


def active_program_rows(db, user, level: ExperienceLevel, limit: int = 4) -> list[dict]:
    """Started programs first, then the programs of the operator's level."""
    from .lp_progress import compute_path_progress, load_paths, progress_map

    rows = []
    for program in load_paths(db):
        pmap = progress_map(db, user.id, program)
        pp = compute_path_progress(program, pmap)
        started = pp.started and not pp.completed_all
        belongs = program.slug in level.paths
        if started or belongs:
            rows.append({"path": program, "pp": pp, "started": started})
    rows.sort(key=lambda row: (0 if row["started"] else 1, -row["pp"].percent, row["path"].phase))
    return rows[:limit]


def has_real_activity(progress_rows: list[Progress], db=None, user_id: int | None = None) -> bool:
    """True once the operator actually engaged with a lab or a program.

    A lab page creates a ``Progress`` row with status ``in_progress`` just by
    being opened; that alone is not activity. Hints live in ``HintUnlock`` (not
    in the row), so the caller passes ``db`` and ``user_id`` to count them.
    """
    for row in progress_rows:
        if row.status == "completed" or row.hints_used or row.time_spent_seconds or row.attempts or row.notes:
            return True
        if row.status == "in_progress" and db is not None and user_id is not None:
            used = db.scalar(
                select(func.count(HintUnlock.id))
                .join(Hint, Hint.id == HintUnlock.hint_id)
                .where(HintUnlock.user_id == user_id, Hint.challenge_id == row.challenge_id)
            )
            if used:
                return True
    return False


def progress_summary(progress_rows: list[Progress]) -> dict:
    completed = [row for row in progress_rows if row.status == "completed"]
    no_hint = [row for row in completed if row.completed_without_hints]
    return {
        "completed": len(completed),
        "in_progress": len([row for row in progress_rows if row.status == "in_progress"]),
        "no_hint": len(no_hint),
        "xp_from_labs": sum(row.xp_awarded for row in completed),
    }