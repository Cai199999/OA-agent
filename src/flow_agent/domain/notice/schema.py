"""公告/通知发布模型。"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field

from flow_agent.domain.common.enums import NoticeScope, Urgency
from flow_agent.domain.leave.schema import EmployeeBinding


class NoticeContext(BaseModel):
    now: datetime
    timezone: str = "Asia/Shanghai"
    binding: EmployeeBinding
    allowed_channels: list[str] = Field(
        default_factory=lambda: ["公告栏", "业主群", "短信"]
    )
    source_text: str | None = None


class NoticeDraft(BaseModel):
    title: str | None = None
    scope: NoticeScope | None = None
    project_id: str | None = None
    building: str | None = None
    valid_from: date | None = None
    valid_to: date | None = None
    channels: list[str] = Field(default_factory=list)
    content_summary: str | None = None
    urgency: Urgency = Urgency.NORMAL
