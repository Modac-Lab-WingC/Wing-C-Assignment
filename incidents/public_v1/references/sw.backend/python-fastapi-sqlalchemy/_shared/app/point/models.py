from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Identity, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class PointAccount(Base):
    """고객 포인트 잔액 (배송비 결제용)."""

    __tablename__ = "point_account"

    member_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    balance: Mapped[int] = mapped_column(Integer)

    def use(self, amount: int) -> None:
        if amount <= 0 or amount > self.balance:
            raise ValueError(f"사용할 수 없는 포인트입니다: {amount}")
        self.balance -= amount


class PointHistory(Base):
    __tablename__ = "point_history"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    member_id: Mapped[int] = mapped_column(BigInteger)
    delta: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
