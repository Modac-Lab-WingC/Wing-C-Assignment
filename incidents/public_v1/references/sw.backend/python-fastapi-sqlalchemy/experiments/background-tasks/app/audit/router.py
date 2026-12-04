from __future__ import annotations

from typing import Annotated

from app.audit import audit_service
from app.audit.schemas import AuditResponse
from app.db import get_db
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

router = APIRouter()


@router.get("/deliveries/{delivery_id}/audits", response_model=list[AuditResponse])
def audits(delivery_id: int, db: Annotated[Session, Depends(get_db)]) -> list[AuditResponse]:
    return [
        AuditResponse.model_validate(a) for a in audit_service.find_by_delivery(db, delivery_id)
    ]
