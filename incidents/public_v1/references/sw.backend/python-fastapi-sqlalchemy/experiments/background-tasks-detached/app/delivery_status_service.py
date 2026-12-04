from __future__ import annotations

from dataclasses import dataclass

from app import status_policy
from app.errors import DeliveryNotFoundError
from app.models import Delivery, Status
from app.schemas import DeliveryResponse
from sqlalchemy import select
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class StatusChange:
    delivery: Delivery
    from_status: Status
    response: DeliveryResponse


def change_status(db: Session, delivery_id: int, target: Status) -> StatusChange:
    """상태 변경 트랜잭션. 커밋이나 롤백으로 끝내고 돌아온다 — 돌아온 뒤에는 커넥션이 풀에 반납돼 있다."""
    try:
        delivery = db.scalars(
            select(Delivery).where(Delivery.id == delivery_id).with_for_update()
        ).one_or_none()
        if delivery is None:
            raise DeliveryNotFoundError(delivery_id)
        from_status = delivery.status
        status_policy.check(from_status, target)  # 위반 시 InvalidTransitionError
        delivery.change_status(target)
        response = DeliveryResponse.model_validate(delivery)  # 커밋 전에 응답을 만들어 둔다
        db.commit()
    except Exception:
        db.rollback()
        raise
    return StatusChange(delivery, from_status, response)
