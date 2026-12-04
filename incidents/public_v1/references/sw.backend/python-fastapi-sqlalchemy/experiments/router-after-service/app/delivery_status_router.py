"""실험: 스타터 서비스(커밋 뒤 refresh, 예외 때 롤백 없음)는 거의 그대로 두고(이전 상태만 함께 돌려줌),
라우터에서 서비스가 끝난 뒤 감사 기록을 새 세션으로 남긴다."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from app import delivery_status_service
from app.audit import audit_service
from app.audit.models import AuditResult
from app.db import get_db
from app.errors import InvalidTransitionError
from app.schemas import ChangeStatusRequest, DeliveryResponse

router = APIRouter(prefix="/deliveries")


@router.patch("/{delivery_id}/status", response_model=DeliveryResponse)
def change_status(
    delivery_id: int,
    request: ChangeStatusRequest,
    x_actor: Annotated[str, Header()],
    db: Annotated[Session, Depends(get_db)],
) -> DeliveryResponse:
    target = request.status
    try:
        delivery, from_status = delivery_status_service.change_status(
            db, delivery_id, target, x_actor
        )
    except InvalidTransitionError as e:
        audit_service.record_in_new_session(
            delivery_id, x_actor, e.from_status, target, AuditResult.FAILURE
        )
        raise
    except Exception:
        audit_service.record_in_new_session(delivery_id, x_actor, None, target, AuditResult.FAILURE)
        raise
    audit_service.record_in_new_session(
        delivery_id, x_actor, from_status, target, AuditResult.SUCCESS
    )
    return DeliveryResponse.model_validate(delivery)
