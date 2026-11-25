"""表单域注册表：新增业务域只注册 Schema/规则/抽取，不改主流程。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from pydantic import BaseModel

from flow_agent.domain.archive.rules import validate_archive
from flow_agent.domain.archive.schema import ArchiveContext, ArchiveDraft
from flow_agent.domain.leave.rules import validate_leave
from flow_agent.domain.leave.schema import LeaveContext, LeaveDraft, ValidationReport
from flow_agent.domain.matter.rules import validate_matter
from flow_agent.domain.matter.schema import MatterContext, MatterDraft
from flow_agent.domain.meeting.rules import validate_meeting
from flow_agent.domain.meeting.schema import MeetingContext, MeetingDraft
from flow_agent.domain.notice.rules import validate_notice
from flow_agent.domain.notice.schema import NoticeContext, NoticeDraft
from flow_agent.domain.purchase.rules import validate_purchase
from flow_agent.domain.purchase.schema import PurchaseContext, PurchaseDraft
from flow_agent.domain.seal.rules import validate_seal
from flow_agent.domain.seal.schema import SealContext, SealDraft
from flow_agent.extraction.leave import LeaveExtractor
from flow_agent.extraction.matter import MatterExtractor


@dataclass(frozen=True)
class FormDomain:
    form_type: str
    request_prefix: str
    draft_model: type[BaseModel]
    context_model: type[BaseModel]
    validate: Callable[[Any, Any], ValidationReport]
    extractor_factory: Callable[[], Any] | None = None


DOMAINS: dict[str, FormDomain] = {
    "LEAVE": FormDomain(
        "LEAVE", "LV", LeaveDraft, LeaveContext, validate_leave, LeaveExtractor
    ),
    "MATTER": FormDomain(
        "MATTER", "GW", MatterDraft, MatterContext, validate_matter, MatterExtractor
    ),
    "MEETING": FormDomain(
        "MEETING", "MT", MeetingDraft, MeetingContext, validate_meeting
    ),
    "SEAL": FormDomain("SEAL", "SZ", SealDraft, SealContext, validate_seal),
    "PURCHASE": FormDomain(
        "PURCHASE", "CG", PurchaseDraft, PurchaseContext, validate_purchase
    ),
    "NOTICE": FormDomain("NOTICE", "TZ", NoticeDraft, NoticeContext, validate_notice),
    "ARCHIVE": FormDomain(
        "ARCHIVE", "GD", ArchiveDraft, ArchiveContext, validate_archive
    ),
}


def get_domain(form_type: str) -> FormDomain:
    domain = DOMAINS.get(form_type.upper())
    if domain is None:
        from flow_agent.common.errors import OaError

        raise OaError("FORM_TYPE_UNSUPPORTED", f"不支持的表单类型：{form_type}", 400)
    return domain
