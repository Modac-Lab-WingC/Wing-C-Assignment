from __future__ import annotations

from app.models import Status


class DeliveryNotFoundError(Exception):
    def __init__(self, delivery_id: int) -> None:
        super().__init__(f"배송 건을 찾을 수 없습니다: {delivery_id}")
        self.delivery_id = delivery_id


class InvalidTransitionError(Exception):
    def __init__(self, from_status: Status, to_status: Status) -> None:
        super().__init__(f"{from_status.value} -> {to_status.value} 전이는 허용되지 않습니다")
        self.from_status = from_status
        self.to_status = to_status
