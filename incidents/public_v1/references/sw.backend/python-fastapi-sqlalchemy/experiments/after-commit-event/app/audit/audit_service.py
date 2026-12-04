from __future__ import annotations

from app.audit import connection_probe
from app.audit.models import AuditResult, DeliveryStatusAudit
from app.db import SessionLocal
from app.models import Status
from sqlalchemy import select
from sqlalchemy.orm import Session


def record_in_new_session(
    delivery_id: int, actor: str, from_status: Status | None, to_status: Status, result: AuditResult
) -> None:
    """감사 기록 1건을 새 세션(자기 트랜잭션)으로 커밋한다."""
    with SessionLocal.begin() as session:
        session.add(
            DeliveryStatusAudit(
                delivery_id=delivery_id,
                actor=actor,
                from_status=from_status,
                to_status=to_status,
                result=result,
            )
        )
        session.flush()
        connection_probe.observe("inside new audit session")


def find_by_delivery(db: Session, delivery_id: int) -> list[DeliveryStatusAudit]:
    stmt = (
        select(DeliveryStatusAudit)
        .where(DeliveryStatusAudit.delivery_id == delivery_id)
        .order_by(DeliveryStatusAudit.created_at.desc(), DeliveryStatusAudit.id.desc())
    )
    return list(db.scalars(stmt))
