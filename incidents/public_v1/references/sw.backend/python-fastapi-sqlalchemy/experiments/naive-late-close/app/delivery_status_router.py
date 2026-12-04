"""실험: naive-late 그대로, 엔드포인트 끝에서 요청 세션을 닫는다 (스레드 수를 풀보다 작게 했을 때 비교용)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from app import delivery_status_service
from app.db import get_db
from app.schemas import ChangeStatusRequest, DeliveryResponse

router = APIRouter(prefix="/deliveries")


@router.patch("/{delivery_id}/status", response_model=DeliveryResponse)
def change_status(
    delivery_id: int,
    request: ChangeStatusRequest,
    x_actor: Annotated[str, Header()],
    db: Annotated[Session, Depends(get_db)],
) -> DeliveryResponse:
    delivery = delivery_status_service.change_status(db, delivery_id, request.status, x_actor)
    response = DeliveryResponse.model_validate(delivery)
    db.close()  # 실험: 엔드포인트 안에서 세션을 닫아 커넥션을 get_db 종료(응답 뒤)까지 쥐지 않게 한다
    return response
