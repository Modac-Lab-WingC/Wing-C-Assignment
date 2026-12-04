from __future__ import annotations

from sqlalchemy.orm import Session

from app.point import point_history_service
from app.point.models import PointAccount


def use(db: Session, member_id: int, amount: int, reason: str) -> None:
    account = db.get(PointAccount, member_id)
    if account is None:
        raise ValueError(f"포인트 계정이 없습니다: {member_id}")
    account.use(amount)
    point_history_service.record(member_id, -amount, reason)
    db.commit()
