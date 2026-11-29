"""Technical tracks (``trilhas técnicas``) and the operator skill matrix.

The platform organizes 97 deliberately vulnerable labs into 12 content
categories (``recon``, ``sqli``, ``xss`` ...). Those categories are how the
catalog is filtered, not how a person develops: someone studying API security
touches JWT labs, BOLA labs, mass-assignment labs and two machines that live in
three different categories.

This module maps every category, lab kind and learning-path domain to a small,
stable set of *technical tracks* and derives a skill level from **completed
labs only**. There is no invented score: a track with no completed lab is
explicitly "sem prática", and the level is a function of how much of the
published content for that track the operator actually finished, weighted by
difficulty.

Nothing here is persisted. The matrix is recomputed from ``Progress`` rows, so
it can never drift from the real record (and can never be inflated by the
frontend).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .models import Challenge, Progress


@dataclass(frozen=True)
class SkillTrack:
    slug: str
    name: str
    short: str
    description: str
    icon: str
    # Content categories whose labs belong to this track.
    categories: tuple[str, ...] = ()
    # Machine kinds always count as red-team territory.
    includes_machines: bool = False
    # Learning-path domains that train this track (used for the "study" link).
    domains: tuple[str, ...] = ()
    # True when the track has no dedicated lab content and is trained inside
    # other tracks (e.g. privilege escalation inside the machines). The UI shows
    # that explicitly instead of inventing a filter with zero target.
    cross_cutting: bool = False
    # A lab may legitimately train two tracks (an SSRF chain is both web and
    # reconnaissance) but the headline weight stays with the primary category.
    related: tuple[str, ...] = ()


# Ordered by how a newcomer should read them given this catalog: web first is
# wrong; reconnaissance is the habit everything else depends on.
TRACKS: tuple[SkillTrack, ...] = (
    SkillTrack(
        slug="recon",
        name="Reconhecimento",
        short="RECON",
        description="Mapear superfície, encontrar o que não deveria estar exposto e transformar coleta bruta em evidência.",
        icon="radar",
        categories=("recon",),
        domains=("osint", "infra"),
        related=("osint", "redteam"),
    ),
    SkillTrack(
        slug="web",
        name="Web Pentesting",
        short="WEB",
        description="Injeção, XSS, SSRF, upload, cache e lógica de negócio em aplicações web reais.",
        icon="browser",
        categories=("sqli", "xss", "server", "upload", "client", "advanced", "logic", "chain"),
        domains=("web",),
        related=("api", "redteam"),
    ),
    SkillTrack(
        slug="auth",
        name="Autenticação e Sessão",
        short="AUTH",
        description="Quebrar identidade: JWT, MFA, reset de senha, fixação de sessão e SSO.",
        icon="key",
        categories=("auth",),
        domains=("web",),
    ),
    SkillTrack(
        slug="access",
        name="Controle de Acesso",
        short="ACESSO",
        description="IDOR, BOLA, BFLA, mass assignment e fronteiras de tenant.",
        icon="lock",
        categories=("access",),
        domains=("api",),
        related=("api",),
    ),
    SkillTrack(
        slug="api",
        name="API Security",
        short="API",
        description="Contratos, versionamento, paginação, GraphQL e batch endpoints.",
        icon="api",
        categories=("api",),
        domains=("api",),
        related=("auth", "access"),
    ),
    SkillTrack(
        slug="linux",
        name="Linux e Sistemas",
        short="LINUX",
        description="Modelo de privilégio, shell, enumeration local e escalada.",
        icon="linux",
        domains=("linux",),
        related=("redteam", "cloud"),
        cross_cutting=True,
    ),
    SkillTrack(
        slug="windows",
        name="Windows e Active Directory",
        short="AD",
        description="Modelo de autenticação Windows, AD e movimento lateral.",
        icon="windows",
        domains=("windows",),
        related=("redteam",),
        cross_cutting=True,
    ),
    SkillTrack(
        slug="redteam",
        name="Red Team",
        short="RED TEAM",
        description="Máquinas completas e cadeias: cada flag exige o estado real do alvo.",
        icon="skull",
        includes_machines=True,
        domains=("redteam",),
        related=("web", "linux", "recon"),
    ),
    SkillTrack(
        slug="cloud",
        name="Cloud e Containers",
        short="CLOUD",
        description="Buckets, IAM, serverless e limites de container.",
        icon="cloud",
        domains=("cloud",),
        related=("linux",),
        cross_cutting=True,
    ),
    SkillTrack(
        slug="malware",
        name="Malware e Forense",
        short="FORENSE",
        description="Análise segura, memória, artefatos e cadeia de custódia.",
        icon="cpu",
        domains=("malware", "forensics"),
        related=("reversing",),
        cross_cutting=True,
    ),
    SkillTrack(
        slug="reversing",
        name="Engenharia Reversa e Binários",
        short="REVERSING",
        description="Leitura de binários, proteções e exploração de memória.",
        icon="code",
        domains=("reversing", "binexp"),
        related=("malware",),
        cross_cutting=True,
    ),
    SkillTrack(
        slug="osint",
        name="OSINT",
        short="OSINT",
        description="Investigação estruturada de pessoas, organizações e superfície externa.",
        icon="search",
        domains=("osint",),
        related=("recon",),
        cross_cutting=True,
    ),
    SkillTrack(
        slug="hardware",
        name="Hardware e Redes",
        short="HARDWARE",
        description="Rádio, firmware, análise física e segurança de rede.",
        icon="wifi",
        domains=("hardware", "rf", "iot"),
        related=("recon",),
        cross_cutting=True,
    ),
    SkillTrack(
        slug="crypto",
        name="Criptografia Aplicada",
        short="CRIPTO",
        description="Integridade, PKI, OIDC e falhas de implementação criptográfica.",
        icon="shield",
        domains=("crypto",),
        related=("auth",),
        cross_cutting=True,
    ),
)

TRACKS_BY_SLUG = {track.slug: track for track in TRACKS}

# Difficulty weight: finishing an insane lab says more about a skill than
# finishing a beginner one, but both count.
DIFFICULTY_WEIGHT = {"beginner": 1.0, "easy": 1.5, "medium": 2.5, "hard": 4.0, "insane": 6.0}

# A track reaches a level at a share of its weighted catalog:
#   0           -> sem prática (no completed lab at all)
#   >= 15%      -> fundamentos
#   >= 40%      -> operacional
#   >= 70%      -> avançado
#   >= 100%     -> dominado
LEVEL_THRESHOLDS = ((100, "dominado", 5), (70, "avancado", 4), (40, "operacional", 3), (15, "fundamentos", 2), (0, "iniciando", 1))

LEVEL_LABELS = {
    "sem-pratica": "Sem prática",
    "iniciando": "Iniciando",
    "fundamentos": "Fundamentos",
    "operacional": "Operacional",
    "avancado": "Avançado",
    "dominado": "Dominado",
}


SKILL_FILTER_VALUES = frozenset(track.slug for track in TRACKS)


def track_program(track_slug: str) -> str:
    """The learning-path program whose domain trains this track."""
    track = TRACKS_BY_SLUG.get(track_slug)
    return track.domains[0] if track and track.domains else ""


def track_challenges(track_slug: str) -> set[str]:
    """Slugs of published labs that train a track (primary or related)."""
    from .content import discover_manifests

    manifests, _errors = discover_manifests()
    primary = {track.slug: track for track in TRACKS}
    track = primary.get(track_slug)
    if not track:
        return set()
    slugs: set[str] = set()
    for data in manifests:
        category = data.get("category", "")
        kind = data.get("kind", "challenge")
        if kind in {"machine", "realistic"}:
            belongs = track_slug == "redteam"
        else:
            belongs = category in track.categories or any(
                slug for slug in track.related if category in primary[slug].categories
            )
        if not belongs and track.related:
            # A lab that primarily trains a related track still demonstrates the
            # competency; only labs with no conceptual link are excluded.
            related_categories = {
                category
                for slug in track.related
                if slug in primary
                for category in primary[slug].categories
            }
            belongs = category in related_categories
        if not belongs and kind in {"machine", "realistic"} and not track.cross_cutting:
            # Machines are cross-cutting: every dedicated track can practise on
            # them. Cross-cutting tracks count them through ``related_done``.
            belongs = True
        if belongs:
            slugs.add(data["slug"])
    return slugs


def track_filter_slugs(track_slug: str) -> str:
    """Comma-separated slugs for the ``/desafios?skill=`` filter."""
    return ",".join(sorted(track_challenges(track_slug)))


def track_for_challenge(challenge: Challenge) -> str:
    """Primary track of one lab. Machines always count as red team."""
    if challenge.kind in {"machine", "realistic"}:
        return "redteam"
    slug = challenge.category.slug if challenge.category else ""
    for track in TRACKS:
        if slug in track.categories:
            return track.slug
    return "web"


def related_tracks_for_challenge(challenge: Challenge) -> list[str]:
    primary = track_for_challenge(challenge)
    track = TRACKS_BY_SLUG.get(primary)
    return [slug for slug in (track.related if track else ()) if slug != primary]


@dataclass
class TrackSkill:
    track: SkillTrack
    total: int = 0
    completed: int = 0
    weight_total: float = 0.0
    weight_done: float = 0.0
    related_done: int = 0
    level: str = "sem-pratica"
    level_index: int = 0
    percent: int = 0
    next_at: int = 15
    next_label: str = "Fundamentos"
    hardest_completed: str = ""
    categories: list[dict] = field(default_factory=list)

    @property
    def label(self) -> str:
        return LEVEL_LABELS.get(self.level, self.level)

    @property
    def practiced(self) -> bool:
        return self.completed > 0


def _level_for(percent: float, completed: int) -> tuple[str, int, int, str]:
    """Return (level key, level index, next threshold, next level label)."""
    if completed <= 0:
        return "sem-pratica", 0, LEVEL_THRESHOLDS[-1][0], "Iniciando"
    ordered = sorted(LEVEL_THRESHOLDS)  # ascending: 0, 15, 40, 70, 100
    reached = ordered[0]
    for entry in ordered:
        if percent >= entry[0]:
            reached = entry
    index = [entry for entry in ordered].index(reached)
    next_entry = ordered[index + 1] if index + 1 < len(ordered) else None
    next_at = next_entry[0] if next_entry else 100
    next_label = LEVEL_LABELS.get(next_entry[1], "Dominado") if next_entry else "Dominado"
    return reached[1], reached[2], next_at, next_label


def skill_matrix(challenges: list[Challenge], progress_rows: list[Progress]) -> list[TrackSkill]:
    """Build the skill matrix from completed labs only.

    ``challenges`` must be the published catalog (with ``category`` loaded);
    ``progress_rows`` are the operator's rows. A lab counts as completed only
    when ``Progress.status == "completed"``, which the platform writes after the
    flag is validated server-side.
    """
    completed_ids = {row.challenge_id for row in progress_rows if row.status == "completed"}
    by_track: dict[str, TrackSkill] = {track.slug: TrackSkill(track) for track in TRACKS}
    category_sets: dict[str, set[str]] = {track.slug: set() for track in TRACKS}
    hardest: dict[str, int] = {}
    order = {"beginner": 1, "easy": 2, "medium": 3, "hard": 4, "insane": 5}
    for challenge in challenges:
        primary = track_for_challenge(challenge)
        item = by_track[primary]
        weight = DIFFICULTY_WEIGHT.get(challenge.difficulty, 2.0)
        item.total += 1
        item.weight_total += weight
        if challenge.category:
            category_sets[primary].add(challenge.category.slug)
        if challenge.id in completed_ids:
            item.completed += 1
            item.weight_done += weight
            rank = order.get(challenge.difficulty, 0)
            if rank > hardest.get(primary, 0):
                hardest[primary] = rank
                item.hardest_completed = challenge.difficulty
        for related in related_tracks_for_challenge(challenge):
            other = by_track.get(related)
            if other and challenge.id in completed_ids:
                other.related_done += 1
    rows = []
    for slug, item in by_track.items():
        item.percent = round(item.weight_done / item.weight_total * 100) if item.weight_total else 0
        item.level, item.level_index, item.next_at, item.next_label = _level_for(item.percent, item.completed)
        slug_to_name = {c.slug: c for c in []}
        item.categories = sorted(category_sets[slug])
        rows.append(item)
    # Deterministic order: tracks with practice first by level, then the rest in
    # their declared order so the list is stable between requests.
    declared = {track.slug: index for index, track in enumerate(TRACKS)}
    rows.sort(key=lambda r: (-r.level_index, 0 if r.practiced else 1, -r.percent, declared[r.track.slug]))
    return rows


def tracks_without_practice(matrix: list[TrackSkill]) -> list[TrackSkill]:
    return [row for row in matrix if not row.practiced]


def strongest_tracks(matrix: list[TrackSkill], limit: int = 3) -> list[TrackSkill]:
    rows = [row for row in matrix if row.practiced]
    rows.sort(key=lambda r: (-r.level_index, -r.percent, r.track.name))
    return rows[:limit]