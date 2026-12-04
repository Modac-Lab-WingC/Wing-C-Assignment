from __future__ import annotations

from datetime import datetime

from app.audit.models import AuditResult
from app.models import Status
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class AuditResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, alias_generator=to_camel, populate_by_name=True)

    id: int
    actor: str
    from_status: Status | None
    to_status: Status
    result: AuditResult
    created_at: datetime
