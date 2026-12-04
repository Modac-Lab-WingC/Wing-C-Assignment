from __future__ import annotations

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from app.models import Status


class ChangeStatusRequest(BaseModel):
    status: Status


class DeliveryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, alias_generator=to_camel, populate_by_name=True)

    id: int
    tracking_no: str
    status: Status


class ErrorResponse(BaseModel):
    code: str
    message: str
