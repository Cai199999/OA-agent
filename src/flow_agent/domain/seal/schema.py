"""用印申请模型。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from flow_agent.domain.common.enums import SealType, Urgency
from flow_agent.domain.leave.schema import EmployeeBinding


class SealContext(BaseModel):
    now: datetime
    timezone: str = "Asia/Shanghai"
    binding: EmployeeBinding
    allowed_seal_types: list[SealType] = Field(default_factory=list)
    max_copies: int = 10
    source_text: str | None = None


class SealDraft(BaseModel):
    seal_type: SealType | None = None
    document_name: str | None = None
    copies: int | None = None
    purpose: str | None = None
    outbound: bool = False
    destination: str | None = None
    contract_no: str | None = None
    project_id: str | None = None
    urgency: Urgency = Urgency.NORMAL
