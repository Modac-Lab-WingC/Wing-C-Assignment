from __future__ import annotations

from app import status_policy
from app.audit import audit_service
from app.audit.models import AuditResult
from app.errors import DeliveryNotFoundError, InvalidTransitionError
from app.models import Delivery, Status
from sqlalchemy import select
from sqlalchemy.orm import Session


def change_status(db: Session, delivery_id: int, target: Status, actor: str) -> Delivery:
    delivery = db.scalars(
        select(Delivery).where(Delivery.id == delivery_id).with_for_update()
    ).one_or_none()
    if delivery is None:
        raise DeliveryNotFoundError(delivery_id)
    # 감사 기록은 상태 변경이 롤백돼도 남아야 하므로(r2) 별도 세션으로 먼저 커밋해 둔다.
    audit_id = audit_service.record(
        delivery_id, actor, delivery.status, target, AuditResult.SUCCESS
    )
    try:
        status_policy.check(delivery.status, target)  # 위반 시 InvalidTransitionError
    except InvalidTransitionError:
        audit_service.mark_failed(db, audit_id)
        raise
    delivery.change_status(target)
    db.commit()
    db.refresh(delivery)
    return delivery
