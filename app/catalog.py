"""Catalog loading shared by the catalog pages and the dashboard.

Kept free of FastAPI imports so the new navigation layer (``v2_web``) can use it
without importing the legacy route module.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .models import Challenge, FlagSubmission, Progress, User


def catalog(db: Session, user: User, kind: str | None = None) -> tuple[list[Challenge], dict, dict]:
    """Published challenges, the operator's progress map and solved flag keys.

    ``kind`` is ``"challenges"``, ``"machines"`` or ``None`` for everything.
    """
    query = select(Challenge).options(
        selectinload(Challenge.category),
        selectinload(Challenge.flags),
    ).where(Challenge.status == "published")
    if kind == "machines":
        query = query.where(Challenge.kind.in_(["machine", "realistic"]))
    elif kind == "challenges":
        query = query.where(Challenge.kind == "challenge")
    challenges = db.scalars(query).all()
    progress_rows = db.scalars(select(Progress).where(Progress.user_id == user.id)).all()
    progress_map = {row.challenge_id: row for row in progress_rows}
    solved: dict[int, set[str]] = {row.challenge_id: set() for row in progress_rows}
    for row in db.scalars(
        select(FlagSubmission).where(FlagSubmission.user_id == user.id, FlagSubmission.status == "correct")
    ).all():
        solved.setdefault(row.challenge_id, set()).add(row.flag_key)
    return challenges, progress_map, solved