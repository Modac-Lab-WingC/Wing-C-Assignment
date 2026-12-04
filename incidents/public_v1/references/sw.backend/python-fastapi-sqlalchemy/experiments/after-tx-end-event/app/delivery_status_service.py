"""실험: 결과는 after_commit / after_rollback 에서 정하고, 기록은 after_transaction_end(세션이 커넥션을
반납한 뒤 호출됨)에서 새 세션으로 남긴다."""

from __future__ import annotations

from typing import Any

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
    _audit_after_transaction_end(db, delivery_id, actor, from_status, target)
    try:
        status_policy.check(from_status, target)  # 위반 시 InvalidTransitionError
        delivery.change_status(target)
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(delivery)
    return delivery


def _audit_after_transaction_end(
    db: Session, delivery_id: int, actor: str, from_status: Status, target: Status
) -> None:
    state: dict[str, Any] = {"result": None, "done": False}

    def on_commit(_s: Session) -> None:
        state["result"] = state["result"] or AuditResult.SUCCESS

    def on_rollback(_s: Session) -> None:
        state["result"] = state["result"] or AuditResult.FAILURE

    def on_end(_s: Session, transaction: Any) -> None:
        if state["done"] or state["result"] is None or transaction.parent is not None:
            return
        state["done"] = True
        connection_probe.observe("after_transaction_end")
        audit_service.record_in_new_session(
            delivery_id, actor, from_status, target, state["result"]
        )

    event.listen(db, "after_commit", on_commit)
    event.listen(db, "after_rollback", on_rollback)
    event.listen(db, "after_transaction_end", on_end)
