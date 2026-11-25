from datetime import date
from decimal import Decimal
from pathlib import Path

from flow_agent.domain.common.enums import DayPeriod, FormType, LeaveType
from flow_agent.domain.leave.rules import validate_leave
from flow_agent.domain.leave.schema import LeaveDraft
from flow_agent.eval.clarify_sim import oracle_answers, run_with_clarification
from flow_agent.eval.dataset import load_cases
from flow_agent.extraction.leave import Prediction
from flow_agent.generation.clarify import Question, questions_for
from flow_agent.generation.graph import LeaveGraph

DATASET = Path(__file__).resolve().parents[1] / "eval" / "datasets" / "v1"


class FakeExtractor:
    """第一次缺原因，看到补充信息后补齐。"""

    def __init__(self) -> None:
        self.calls = 0

    def extract(self, case):
        self.calls += 1
        reason = "家里有事" if "补充信息" in case.input else None
        return Prediction(
            form_type=FormType.LEAVE,
            fields={
                "leave_type": LeaveType.PERSONAL,
                "start_date": date(2026, 11, 30),
                "end_date": date(2026, 11, 30),
                "start_period": DayPeriod.FULL,
                "end_period": DayPeriod.FULL,
                "duration_days": Decimal("1"),
                "reason": reason,
                "handover_actor_id": None,
                "attachment_ids": [],
                "retroactive": False,
            },
            missing_fields=[] if reason else ["reason"],
            submittable=bool(reason),
            prompt_tokens=10,
            completion_tokens=5,
        )


def _case(case_id: str):
    return next(case for case in load_cases(DATASET, "leave-40") if case.id == case_id)


def test_questions_only_for_blocking_fields() -> None:
    case = _case("leave-033")
    draft = LeaveDraft(
        leave_type=LeaveType.PERSONAL,
        start_date=date(2026, 12, 2),
        end_date=date(2026, 12, 2),
        start_period=DayPeriod.FULL,
        end_period=DayPeriod.FULL,
        duration_days=Decimal("1"),
        reason=None,
    )
    report = validate_leave(draft, case.context)
    questions = questions_for(report, draft)
    assert [question.field for question in questions] == ["reason"]


def test_balance_rejection_is_not_a_question() -> None:
    case = _case("leave-011")
    draft = LeaveDraft(
        leave_type=LeaveType.ANNUAL,
        start_date=date(2026, 11, 30),
        end_date=date(2026, 12, 2),
        start_period=DayPeriod.FULL,
        end_period=DayPeriod.FULL,
        duration_days=Decimal("3"),
        reason=None,
    )
    report = validate_leave(draft, case.context)
    assert "R-LV-01" in report.failed_codes
    assert questions_for(report, draft) == []


def test_questions_limited_to_three() -> None:
    case = _case("leave-010")
    report = validate_leave(LeaveDraft(), case.context)
    assert len(questions_for(report, LeaveDraft())) == 3


def test_oracle_answers_formats_period_and_handover() -> None:
    answers = oracle_answers(
        [
            Question("start_period", "上午还是下午？"),
            Question("handover_actor_id", "交接给谁？"),
            Question("reason", "原因？"),
        ],
        {"start_period": "AM", "handover_actor_id": "10020", "reason": None},
    )
    assert answers == ["开始时段：上午", "交接人：10020"]


def test_graph_asks_then_resolves() -> None:
    case = _case("leave-004")
    graph = LeaveGraph(FakeExtractor())

    first = graph.run(case, rounds=0)
    assert first["report"].submittable is False
    assert [question.field for question in first["questions"]] == ["reason"]
    assert first["needs_user_input"] is True

    final, rounds, prompt_tokens, completion_tokens = run_with_clarification(
        graph, case
    )
    assert final["report"].submittable is True
    assert rounds == 1
    assert prompt_tokens == 20
    assert completion_tokens == 10
