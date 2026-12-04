"""실험: accepted 그대로, 상태 변경 엔드포인트만 async def (동기 세션을 이벤트 루프에서 직접 호출)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from app import delivery_status_facade
from app.db import get_db
from app.schemas import ChangeStatusRequest, DeliveryResponse

router = APIRouter(prefix="/deliveries")


@router.patch("/{delivery_id}/status", response_model=DeliveryResponse)
async def change_status(
    delivery_id: int,
    request: ChangeStatusRequest,
    x_actor: Annotated[str, Header()],
    db: Annotated[Session, Depends(get_db)],
) -> DeliveryResponse:
    delivery = delivery_status_facade.change_status(db, delivery_id, request.status, x_actor)
    return DeliveryResponse.model_validate(delivery)
