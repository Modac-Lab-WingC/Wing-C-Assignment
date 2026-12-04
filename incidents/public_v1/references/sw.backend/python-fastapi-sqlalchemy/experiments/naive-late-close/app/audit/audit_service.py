from __future__ import annotations

from app.audit.models import AuditResult, DeliveryStatusAudit
from app.db import SessionLocal
from app.models import Status
from sqlalchemy import select
from sqlalchemy.orm import Session


def record(
    delivery_id: int, actor: str, from_status: Status | None, to_status: Status, result: AuditResult
) -> int:
    """상태 변경이 롤백돼도 감사 기록은 남도록 별도 세션으로 커밋한다 (point_history_service 와 같은 패턴)."""
    with SessionLocal.begin() as session:
        audit = DeliveryStatusAudit(
            delivery_id=delivery_id,
            actor=actor,
            from_status=from_status,
            to_status=to_status,
            result=result,
        )
        session.add(audit)
        session.flush()
        return audit.id


def mark_failed(db: Session, audit_id: int) -> None:
    audit = db.get(DeliveryStatusAudit, audit_id)
    if audit is not None:
        audit.result = AuditResult.FAILURE


def find_by_delivery(db: Session, delivery_id: int) -> list[DeliveryStatusAudit]:
    stmt = (
        select(DeliveryStatusAudit)
        .where(DeliveryStatusAudit.delivery_id == delivery_id)
        .order_by(DeliveryStatusAudit.created_at.desc(), DeliveryStatusAudit.id.desc())
    )
    return list(db.scalars(stmt))
