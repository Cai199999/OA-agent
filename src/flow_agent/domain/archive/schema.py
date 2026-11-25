"""文档归档元数据模型。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from flow_agent.domain.common.enums import ArchiveDocType, SecurityLevel
from flow_agent.domain.leave.schema import EmployeeBinding


class ArchiveContext(BaseModel):
    now: datetime
    timezone: str = "Asia/Shanghai"
    binding: EmployeeBinding
    allowed_extensions: list[str] = Field(
        default_factory=lambda: [".pdf", ".docx", ".jpg", ".png"]
    )
    source_text: str | None = None


class ArchiveDraft(BaseModel):
    file_name: str | None = None
    doc_type: ArchiveDocType | None = None
    year: int | None = None
    security_level: SecurityLevel | None = None
    retention_years: int | None = None
    project_id: str | None = None
    keywords: list[str] = Field(default_factory=list)
