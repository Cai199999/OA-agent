"""R2 追问评测：用期望字段模拟用户回答，驱动 LangGraph 多轮。

真实用户不会总是知道内部编码，所以这里只用于评测追问策略，不代表生产交互。
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from flow_agent.domain.common.enums import DayPeriod
from flow_agent.eval.dataset import LeaveCase
from flow_agent.generation.clarify import Question
from flow_agent.generation.graph import LeaveGraph, LeaveState

_FIELD_PREFIX = {
    "leave_type": "请假类型",
    "start_date": "开始日期",
    "end_date": "结束日期",
    "start_period": "开始时段",
    "end_period": "结束时段",
    "duration_days": "请假天数",
    "reason": "原因",
    "handover_actor_id": "交接人",
    "attachment_ids": "附件",
}

_PERIOD_TEXT = {
    DayPeriod.AM: "上午",
    DayPeriod.PM: "下午",
    DayPeriod.FULL: "全天",
    "AM": "上午",
    "PM": "下午",
    "FULL": "全天",
}


def _format_value(field: str, value: Any) -> str | None:
    if value is None or value == [] or value == "":
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (list, tuple)):
        return "、".join(str(item) for item in value)
    if field in {"start_period", "end_period"}:
        return _PERIOD_TEXT.get(value, str(value))
    return str(value)


def oracle_answers(
    questions: list[Question], expected_fields: dict[str, Any]
) -> list[str]:
    """用期望字段回答追问；答不出的字段直接跳过。"""

    answers: list[str] = []
    for question in questions:
        value = expected_fields.get(question.field)
        formatted = _format_value(question.field, value)
        if formatted is None:
            continue
        prefix = _FIELD_PREFIX.get(question.field, question.field)
        answers.append(f"{prefix}：{formatted}")
    return answers


def run_with_clarification(
    graph: LeaveGraph,
    case: LeaveCase,
    *,
    max_rounds: int = 3,
) -> tuple[LeaveState, int, int, int]:
    """返回最终状态、追问轮次与累计 token。"""

    current = case
    rounds = 0
    prompt_tokens = 0
    completion_tokens = 0
    state = graph.run(current, rounds=rounds)
    while True:
        prediction = state.get("prediction")
        if prediction is not None:
            prompt_tokens += prediction.prompt_tokens
            completion_tokens += prediction.completion_tokens
        if state.get("final_submittable"):
            break
        questions = state.get("questions") or []
        if not questions or rounds >= max_rounds:
            break
        rounds += 1
        answers = oracle_answers(questions, case.expected.fields)
        if not answers:
            break
        merged_input = current.input + "\n补充信息：" + "；".join(answers)
        current = current.model_copy(update={"input": merged_input})
        state = graph.run(current, rounds=rounds)
    return state, rounds, prompt_tokens, completion_tokens
