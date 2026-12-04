from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Enum, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Status(str, enum.Enum):
    """배송 상태. 허용되는 전이는 status_policy 가 정한다."""

    CREATED = "CREATED"  # 접수
    READY = "READY"  # 출고 대기
    SHIPPED = "SHIPPED"  # 출고 완료
    DELIVERED = "DELIVERED"  # 배송 완료
    CANCELED = "CANCELED"  # 취소


class Delivery(Base):
    __tablename__ = "delivery"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tracking_no: Mapped[str] = mapped_column(String(20))
    status: Mapped[Status] = mapped_column(Enum(Status, native_enum=False, length=20))
    updated_at: Mapped[datetime] = mapped_column(DateTime)

    def change_status(self, status: Status) -> None:
        self.status = status
        self.updated_at = datetime.now()
