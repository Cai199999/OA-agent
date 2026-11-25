"""字段级证据与校验结果落库。"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from flow_agent.config import get_settings
from flow_agent.domain.common.enums import EvidenceSource
from flow_agent.domain.leave.schema import LeaveContext, LeaveDraft, ValidationReport
from flow_agent.persistence.models import (
    FieldEvidence,
    Request,
    RequestField,
    ValidationResult,
)


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def write_fields_and_evidence(
    session: Session,
    request: Request,
    draft: LeaveDraft,
    context: LeaveContext,
    report: ValidationReport,
) -> None:
    """写入字段、来源证据与派生证据；每个字段至少一条证据。"""

    source_ref = f"llm:{get_settings().llm_model}"
    ordinal = 0

    for name, value in draft.model_dump(mode="json").items():
        session.add(
            RequestField(
                request_id=request.id,
                field_name=name,
                field_value=value,
                ordinal=ordinal,
            )
        )
        session.add(
            FieldEvidence(
                request_id=request.id,
                field_name=name,
                source_type=EvidenceSource.MODEL.value,
                source_ref=source_ref,
                value_text=_text(value),
                confidence=0.9,
            )
        )
        ordinal += 1

    draft_field_names = set(draft.model_dump(mode="json"))
    context_fields = {
        "applicant_actor_id": request.applicant_actor_id,
        "employee_no": request.applicant_employee_no,
        "dept_id": request.dept_id,
        "project_id": request.project_id,
        "source_text": context.source_text,
    }
    for name, value in context_fields.items():
        if value is None or name in draft_field_names:
            continue
        session.add(
            RequestField(
                request_id=request.id,
                field_name=name,
                field_value=value,
                ordinal=ordinal,
            )
        )
        session.add(
            FieldEvidence(
                request_id=request.id,
                field_name=name,
                source_type=EvidenceSource.CONTEXT.value,
                source_ref="binding",
                value_text=_text(value),
                confidence=1.0,
            )
        )
        ordinal += 1

    derived = {
        "computed_duration": (
            str(report.computed_duration)
            if report.computed_duration is not None
            else None
        ),
        "approval_chain": [node.model_dump() for node in report.approval_chain],
    }
    for name, value in derived.items():
        if value is None or value == []:
            continue
        session.add(
            RequestField(
                request_id=request.id,
                field_name=name,
                field_value=value,
                ordinal=ordinal,
            )
        )
        session.add(
            FieldEvidence(
                request_id=request.id,
                field_name=name,
                source_type=EvidenceSource.RULE.value,
                source_ref="R-LV-02/R-LV-10",
                value_text=_text(value),
                confidence=1.0,
            )
        )
        ordinal += 1


def write_validation(
    session: Session, request: Request, report: ValidationReport
) -> None:
    for outcome in report.outcomes:
        session.add(
            ValidationResult(
                request_id=request.id,
                rule_code=outcome.rule_code,
                severity=outcome.severity.value,
                ok=outcome.ok,
                message=outcome.message[:512],
                field_name=outcome.field,
            )
        )
