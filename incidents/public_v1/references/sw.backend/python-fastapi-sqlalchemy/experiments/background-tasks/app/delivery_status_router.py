"""실험: 감사 기록을 FastAPI BackgroundTasks 로 응답 뒤에 남긴다. 실패 응답도 직접 돌려줘서(JSONResponse)
백그라운드 작업이 붙게 한다 (예외를 던지면 FastAPI 는 작업을 버린다 — background-tasks-raise 참고)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Header
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import delivery_status_service
from app.audit import audit_service
from app.audit.models import AuditResult
from app.db import get_db
from app.errors import DeliveryNotFoundError, InvalidTransitionError
from app.schemas import ChangeStatusRequest, DeliveryResponse, ErrorResponse

router = APIRouter(prefix="/deliveries")


@router.patch("/{delivery_id}/status", response_model=DeliveryResponse)
def change_status(
    delivery_id: int,
    request: ChangeStatusRequest,
    x_actor: Annotated[str, Header()],
    background_tasks: BackgroundTasks,
    db: Annotated[Session, Depends(get_db)],
) -> DeliveryResponse | JSONResponse:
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
        return _error(409, "INVALID_TRANSITION", str(e))
    except DeliveryNotFoundError as e:
        background_tasks.add_task(
            audit_service.record_in_new_session,
            delivery_id,
            x_actor,
            None,
            target,
            AuditResult.FAILURE,
        )
        return _error(404, "DELIVERY_NOT_FOUND", str(e))
    except Exception:
        background_tasks.add_task(
            audit_service.record_in_new_session,
            delivery_id,
            x_actor,
            None,
            target,
            AuditResult.FAILURE,
        )
        return _error(500, "INTERNAL_ERROR", "상태 변경 중 오류가 발생했습니다")
    background_tasks.add_task(
        audit_service.record_in_new_session,
        delivery_id,
        x_actor,
        change.from_status,
        target,
        AuditResult.SUCCESS,
    )
    return DeliveryResponse.model_validate(change.delivery)


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code, content=ErrorResponse(code=code, message=message).model_dump()
    )
