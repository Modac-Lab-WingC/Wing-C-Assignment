from __future__ import annotations

from app.audit.models import AuditResult, DeliveryStatusAudit
from app.models import Status
from sqlalchemy import select
from sqlalchemy.orm import Session


def record(
    db: Session,
    delivery_id: int,
    actor: str,
    from_status: Status | None,
    to_status: Status,
    result: AuditResult,
) -> None:
    """감사 기록 1건을 커밋한다. 상태 변경 트랜잭션이 끝난(커밋·롤백) 뒤에만 부른다
    (delivery_status_facade). 열린 트랜잭션 안에서 부르면 그 트랜잭션과 함께 커밋·롤백되므로 r2 를 못 지킨다."""
    db.add(
        DeliveryStatusAudit(
            delivery_id=delivery_id,
            actor=actor,
            from_status=from_status,
            to_status=to_status,
            result=result,
        )
    )
    db.commit()


def find_by_delivery(db: Session, delivery_id: int) -> list[DeliveryStatusAudit]:
    stmt = (
        select(DeliveryStatusAudit)
        .where(DeliveryStatusAudit.delivery_id == delivery_id)
        .order_by(DeliveryStatusAudit.created_at.desc(), DeliveryStatusAudit.id.desc())
    )
    return list(db.scalars(stmt))
