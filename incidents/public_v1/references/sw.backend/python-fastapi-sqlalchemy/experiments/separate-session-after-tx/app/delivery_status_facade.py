"""실험: accepted 와 같은 순서(상태 변경 트랜잭션이 커밋·롤백으로 끝난 뒤 기록)인데, 감사 기록만 요청 세션이
아니라 새 세션(point_history_service 와 같은 패턴)으로 남긴다. Java 판 jdbc-after-tx 에 해당."""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app import delivery_status_service
from app.audit import audit_service
from app.audit.models import AuditResult
from app.errors import InvalidTransitionError
from app.models import Delivery, Status

log = logging.getLogger(__name__)


def change_status(db: Session, delivery_id: int, target: Status, actor: str) -> Delivery:
    try:
        change = delivery_status_service.change_status(db, delivery_id, target)
    except InvalidTransitionError as e:
        _audit(delivery_id, actor, e.from_status, target, AuditResult.FAILURE)
        raise
    except Exception:
        _audit(delivery_id, actor, None, target, AuditResult.FAILURE)
        raise
    _audit(delivery_id, actor, change.from_status, target, AuditResult.SUCCESS)
    return change.delivery


def _audit(
    delivery_id: int, actor: str, from_status: Status | None, target: Status, result: AuditResult
) -> None:
    try:
        audit_service.record_in_new_session(delivery_id, actor, from_status, target, result)
    except Exception:
        log.exception(
            "AUDIT_WRITE_FAILED delivery_id=%s from=%s to=%s result=%s",
            delivery_id,
            from_status,
            target,
            result,
        )
