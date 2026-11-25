"""公文要素模型。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from flow_agent.domain.common.enums import DocType, SecurityLevel, Urgency
from flow_agent.domain.leave.schema import EmployeeBinding


class MatterNumbering(BaseModel):
    dept_code: str = "物"
    seq_width: int = 4


class MatterRuleConfig(BaseModel):
    title_min: int = 4
    title_max: int = 80
    max_addressee: int = 10
    max_cc: int = 10


class MatterContext(BaseModel):
    now: datetime
    timezone: str = "Asia/Shanghai"
    binding: EmployeeBinding
    directory: dict[str, str] = Field(default_factory=dict)
    numbering: MatterNumbering = Field(default_factory=MatterNumbering)
    source_text: str | None = None
    rules: MatterRuleConfig = Field(default_factory=MatterRuleConfig)


class MatterDraft(BaseModel):
    doc_type: DocType | None = None
    title: str | None = None
    addressee: list[str] = Field(default_factory=list)
    cc: list[str] = Field(default_factory=list)
    security_level: SecurityLevel | None = None
    urgency: Urgency = Urgency.NORMAL
    project_id: str | None = None
    reason: str | None = None
    doc_number: str | None = None
