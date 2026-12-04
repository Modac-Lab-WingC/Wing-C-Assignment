"""상태 변경 후 감사 기록.

상태 변경 트랜잭션이 커밋이나 롤백으로 끝난 다음에(커넥션 반납 뒤) 같은 요청 세션으로 감사 기록을 따로 커밋한다.
그래서 요청 하나가 커넥션 풀에서 커넥션을 두 개 동시에 쥐지 않고(풀 8 · 동시 요청 32 에서 교착 없음),
결과(SUCCESS/FAILURE)는 확정된 뒤에 기록된다.
"""

from __future__ import annotations

import logging

from app import delivery_status_service
from app.audit import audit_service
from app.audit.models import AuditResult
from app.errors import InvalidTransitionError
from app.models import Delivery, Status
from sqlalchemy.orm import Session

log = logging.getLogger(__name__)


def change_status(db: Session, delivery_id: int, target: Status, actor: str) -> Delivery:
    try:
        change = delivery_status_service.change_status(db, delivery_id, target)
    except InvalidTransitionError as e:
        _audit(db, delivery_id, actor, e.from_status, target, AuditResult.FAILURE)
        raise
    except Exception:
        _audit(
            db, delivery_id, actor, None, target, AuditResult.FAILURE
        )  # 이전 상태를 알 수 없는 실패
        raise
    _audit(db, delivery_id, actor, change.from_status, target, AuditResult.SUCCESS)
    return change.delivery


def _audit(
    db: Session,
    delivery_id: int,
    actor: str,
    from_status: Status | None,
    target: Status,
    result: AuditResult,
) -> None:
    try:
        audit_service.record(db, delivery_id, actor, from_status, target, result)
    except Exception:
        # 상태 변경 결과는 이미 확정됐다. 기록 실패로 응답을 바꾸지 않고, 보완 처리할 수 있게 남긴다.
        db.rollback()
        log.exception(
            "AUDIT_WRITE_FAILED delivery_id=%s from=%s to=%s result=%s",
            delivery_id,
            from_status,
            target,
            result,
        )
