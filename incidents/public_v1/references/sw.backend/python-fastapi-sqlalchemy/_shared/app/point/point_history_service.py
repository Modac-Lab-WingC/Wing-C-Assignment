from __future__ import annotations

from app.db import SessionLocal
from app.point.models import PointHistory


def record(member_id: int, delta: int, reason: str) -> None:
    with SessionLocal.begin() as session:
        session.add(PointHistory(member_id=member_id, delta=delta, reason=reason))
