"""배송 상태 전이 규칙."""

from __future__ import annotations

from app.errors import InvalidTransitionError
from app.models import Status

ALLOWED: dict[Status, frozenset[Status]] = {
    Status.CREATED: frozenset({Status.READY, Status.CANCELED}),
    Status.READY: frozenset({Status.SHIPPED, Status.CANCELED}),
    Status.SHIPPED: frozenset({Status.DELIVERED}),
    Status.DELIVERED: frozenset(),
    Status.CANCELED: frozenset(),
}


def check(from_status: Status, to_status: Status) -> None:
    if to_status not in ALLOWED[from_status]:
        raise InvalidTransitionError(from_status, to_status)
