from __future__ import annotations

import enum
from datetime import datetime

from app.db import Base
from app.models import Status
from sqlalchemy import BigInteger, DateTime, Enum, String
from sqlalchemy.orm import Mapped, mapped_column


class AuditResult(str, enum.Enum):
    SUCCESS = "SUCCESS"
    FAILURE = "FAILURE"


class DeliveryStatusAudit(Base):
    __tablename__ = "delivery_status_audit"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    delivery_id: Mapped[int] = mapped_column(BigInteger)
    actor: Mapped[str] = mapped_column(String(64))
    from_status: Mapped[Status | None] = mapped_column(
        Enum(Status, native_enum=False, length=20), nullable=True
    )
    to_status: Mapped[Status] = mapped_column(Enum(Status, native_enum=False, length=20))
    result: Mapped[AuditResult] = mapped_column(Enum(AuditResult, native_enum=False, length=10))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
