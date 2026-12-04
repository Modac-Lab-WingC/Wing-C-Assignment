"""실험: 상태 변경 트랜잭션이 끝난 "뒤"라고 보고 SQLAlchemy 세션 이벤트(after_commit / after_rollback)에서
감사 기록을 새 세션으로 남긴다 (Java 판 afterCompletion + REQUIRES_NEW 에 해당)."""

from __future__ import annotations

from app import status_policy
from app.audit import audit_service, connection_probe
from app.audit.models import AuditResult
from app.errors import DeliveryNotFoundError
from app.models import Delivery, Status
from sqlalchemy import event, select
from sqlalchemy.orm import Session


def change_status(db: Session, delivery_id: int, target: Status, actor: str) -> Delivery:
    delivery = db.scalars(
        select(Delivery).where(Delivery.id == delivery_id).with_for_update()
    ).one_or_none()
    if delivery is None:
        raise DeliveryNotFoundError(delivery_id)
    from_status = delivery.status
    _audit_when_transaction_ends(db, delivery_id, actor, from_status, target)
    try:
        status_policy.check(from_status, target)  # 위반 시 InvalidTransitionError
        delivery.change_status(target)
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(delivery)
    return delivery


def _audit_when_transaction_ends(
    db: Session, delivery_id: int, actor: str, from_status: Status, target: Status
) -> None:
    done = False

    def write(result: AuditResult, where: str) -> None:
        nonlocal done
        if done:
            return
        done = True
        connection_probe.observe(where)
        audit_service.record_in_new_session(delivery_id, actor, from_status, target, result)

    event.listen(
        db, "after_commit", lambda _s: write(AuditResult.SUCCESS, "after_commit"), once=True
    )
    event.listen(
        db, "after_rollback", lambda _s: write(AuditResult.FAILURE, "after_rollback"), once=True
    )
