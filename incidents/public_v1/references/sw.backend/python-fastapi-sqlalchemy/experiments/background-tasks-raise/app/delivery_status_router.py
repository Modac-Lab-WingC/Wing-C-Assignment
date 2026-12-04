"""실험: BackgroundTasks 에 작업을 붙인 뒤 예외를 다시 던지는(가장 손쉬운) 형태 — FastAPI 가 작업을 버리는지 확인."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Header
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
    background_tasks: BackgroundTasks,
    db: Annotated[Session, Depends(get_db)],
) -> DeliveryResponse:
    target = request.status
    try:
        change = delivery_status_service.change_status(db, delivery_id, target)
    except InvalidTransitionError as e:
        background_tasks.add_task(
            audit_service.record_in_new_session,
            delivery_id,
            x_actor,
            e.from_status,
            target,
            AuditResult.FAILURE,
        )
        raise
    except Exception:
        background_tasks.add_task(
            audit_service.record_in_new_session,
            delivery_id,
            x_actor,
            None,
            target,
            AuditResult.FAILURE,
        )
        raise
    background_tasks.add_task(
        audit_service.record_in_new_session,
        delivery_id,
        x_actor,
        change.from_status,
        target,
        AuditResult.SUCCESS,
    )
    return DeliveryResponse.model_validate(change.delivery)
