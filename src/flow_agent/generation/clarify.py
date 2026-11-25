"""追问策略：只问阻塞字段，不替用户做选择。"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from flow_agent.domain.common.enums import LeaveType
from flow_agent.domain.leave.schema import LeaveDraft, ValidationReport

MAX_QUESTIONS_PER_ROUND = 3

FIELD_LABELS = {
    "leave_type": "请假类型（年假/病假/事假/调休等）",
    "start_date": "开始日期",
    "end_date": "结束日期",
    "start_period": "开始时段（上午/下午）",
    "end_period": "结束时段（上午/下午）",
    "duration_days": "请假天数",
    "reason": "请假原因",
    "handover_actor_id": "交接人",
    "attachment_ids": "病假证明附件",
}

FIELD_QUESTIONS = {
    "leave_type": "是年假、病假、事假还是调休？",
    "start_date": "从哪天开始请假？",
    "end_date": "请到哪天？",
    "start_period": "是上午还是下午？",
    "end_period": "结束时段是上午还是下午？",
    "duration_days": "一共请几天？",
    "reason": "请假原因是什么？",
    "handover_actor_id": "工作交接给谁？",
    "attachment_ids": "请上传病假证明附件。",
}


@dataclass(frozen=True, slots=True)
class Question:
    field: str
    text: str
    options: tuple[str, ...] = ()


def _missing_required(draft: LeaveDraft) -> list[str]:
    missing: list[str] = []
    if draft.leave_type is None:
        missing.append("leave_type")
    if draft.start_date is None:
        missing.append("start_date")
    if draft.duration_days != Decimal("0.5") and draft.end_date is None:
        missing.append("end_date")
    if draft.leave_type in {LeaveType.SICK, LeaveType.PERSONAL} and not draft.reason:
        missing.append("reason")
    if draft.duration_days == Decimal("0.5"):
        if draft.start_period is None:
            missing.append("start_period")
        if draft.end_period is None and draft.start_date is not None:
            missing.append("end_period")
    return missing


def blocking_fields(report: ValidationReport, draft: LeaveDraft) -> list[str]:
    """阻塞字段全集（用于 missing_fields 与追问）。"""

    failed = {
        outcome.rule_code
        for outcome in report.outcomes
        if not outcome.ok and outcome.severity.value == "BLOCK"
    }
    fields: list[str] = []

    def add(field: str) -> None:
        if field not in fields:
            fields.append(field)

    if "R-LV-00" in failed:
        for field in _missing_required(draft):
            add(field)
    if "R-LV-14" in failed:
        add("start_date")
        add("end_date")
    if "R-LV-15" in failed:
        add("start_period")
        if draft.start_date is not None:
            add("end_period")
    if "R-LV-08" in failed:
        add("attachment_ids")
    if "R-LV-09" in failed:
        add("handover_actor_id")
    return fields


def questions_for(
    report: ValidationReport,
    draft: LeaveDraft,
    *,
    max_questions: int = MAX_QUESTIONS_PER_ROUND,
) -> list[Question]:
    """从阻塞规则推导追问；余额/重叠/值守等不可通过追问修复的规则不提问。"""

    questions: list[Question] = []
    for field in blocking_fields(report, draft)[:max_questions]:
        label = FIELD_LABELS.get(field, field)
        text = FIELD_QUESTIONS.get(field, f"请补充{label}。")
        options = ("上午", "下午") if field in {"start_period", "end_period"} else ()
        questions.append(Question(field=field, text=text, options=options))
    return questions
