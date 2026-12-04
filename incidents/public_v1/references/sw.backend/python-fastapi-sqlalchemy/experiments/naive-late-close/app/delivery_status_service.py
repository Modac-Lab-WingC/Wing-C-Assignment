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
    from_status = delivery.status
    try:
        status_policy.check(from_status, target)  # 위반 시 InvalidTransitionError
    except InvalidTransitionError:
        # 이 트랜잭션은 롤백되므로 실패 기록은 별도 세션으로 따로 커밋한다.
        audit_service.record(delivery_id, actor, from_status, target, AuditResult.FAILURE)
        raise
    delivery.change_status(target)
    audit_service.record(delivery_id, actor, from_status, target, AuditResult.SUCCESS)
    db.commit()
    db.refresh(delivery)
    return delivery
