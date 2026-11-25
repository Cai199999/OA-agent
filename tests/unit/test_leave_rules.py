"""请假规则单测：每条规则至少一个正例/反例。"""

from datetime import date, datetime, timezone
from decimal import Decimal

from flow_agent.domain.common.enums import DayPeriod, LeaveType
from flow_agent.domain.leave.rules import validate_leave
from flow_agent.domain.leave.schema import (
    DateRange,
    EmployeeBinding,
    LeaveContext,
    LeaveDraft,
    WorkCalendar,
)

BINDING = EmployeeBinding(
    employee_no="E1001",
    dept_id="IT",
    position_id="ENG",
    project_id="P-3",
    approver_actor_id="10010",
    dept_head_actor_id="10011",
    hr_actor_id="10012",
    hr_head_actor_id="10013",
)


def context(**overrides) -> LeaveContext:
    data = {
        "now": datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc),
        "timezone": "Asia/Shanghai",
        "binding": BINDING,
        "calendar": WorkCalendar(),
        "leave_balance": {
            LeaveType.ANNUAL: Decimal("5"),
            LeaveType.SICK: Decimal("10"),
            LeaveType.PERSONAL: Decimal("3"),
            LeaveType.COMPENSATORY: Decimal("2"),
            LeaveType.MARRIAGE: Decimal("3"),
            LeaveType.BEREAVEMENT: Decimal("3"),
        },
        "project_staff_count": 3,
        "project_min_staffing": 2,
    }
    data.update(overrides)
    return LeaveContext(**data)


def draft(**overrides) -> LeaveDraft:
    data = {
        "leave_type": LeaveType.ANNUAL,
        "start_date": date(2026, 12, 2),
        "end_date": date(2026, 12, 3),
        "start_period": DayPeriod.FULL,
        "end_period": DayPeriod.FULL,
        "duration_days": Decimal("2"),
        "reason": "回老家",
    }
    data.update(overrides)
    return LeaveDraft(**data)


def failed(report) -> set[str]:
    return report.failed_codes


def test_happy_path() -> None:
    report = validate_leave(draft(), context())
    assert report.submittable is True
    assert report.failed_codes == set()
    assert report.computed_duration == Decimal("2")


def test_balance_insufficient() -> None:
    report = validate_leave(
        draft(duration_days=Decimal("3"), end_date=date(2026, 12, 4)),
        context(leave_balance={LeaveType.ANNUAL: Decimal("1")}),
    )
    assert "R-LV-01" in failed(report)
    assert report.submittable is False


def test_start_must_be_workday() -> None:
    report = validate_leave(
        draft(
            start_date=date(2026, 12, 5),
            end_date=date(2026, 12, 7),
            duration_days=Decimal("1"),
        ),
        context(),
    )
    assert "R-LV-02" in failed(report)


def test_duration_must_match_calendar() -> None:
    report = validate_leave(draft(duration_days=Decimal("1")), context())
    assert "R-LV-02" in failed(report)


def test_half_day_am_is_valid() -> None:
    report = validate_leave(
        draft(
            start_date=date(2026, 12, 2),
            end_date=date(2026, 12, 2),
            start_period=DayPeriod.AM,
            end_period=DayPeriod.AM,
            duration_days=Decimal("0.5"),
        ),
        context(),
    )
    assert report.submittable is True
    assert report.failed_codes == set()


def test_half_day_must_specify_period() -> None:
    report = validate_leave(
        draft(
            start_date=date(2026, 12, 2),
            end_date=date(2026, 12, 2),
            start_period=DayPeriod.FULL,
            end_period=DayPeriod.FULL,
            duration_days=Decimal("0.5"),
        ),
        context(),
    )
    assert "R-LV-03" in failed(report)


def test_min_unit_days() -> None:
    report = validate_leave(draft(duration_days=Decimal("0.3")), context())
    assert "R-LV-03" in failed(report)


def test_past_date_blocked() -> None:
    report = validate_leave(
        draft(
            start_date=date(2026, 11, 20),
            end_date=date(2026, 11, 20),
            duration_days=Decimal("1"),
            retroactive=False,
        ),
        context(),
    )
    assert "R-LV-04" in failed(report)


def test_retroactive_with_reason_allowed() -> None:
    report = validate_leave(
        draft(
            start_date=date(2026, 11, 20),
            end_date=date(2026, 11, 20),
            duration_days=Decimal("1"),
            retroactive=True,
            reason="补请",
        ),
        context(),
    )
    assert "R-LV-04" not in failed(report)
    assert report.submittable is True


def test_overlap_blocked() -> None:
    report = validate_leave(
        draft(),
        context(
            existing_leaves=[
                DateRange(
                    start=date(2026, 12, 2),
                    end=date(2026, 12, 3),
                    leave_type=LeaveType.ANNUAL,
                )
            ]
        ),
    )
    assert "R-LV-05" in failed(report)


def test_consecutive_limit() -> None:
    report = validate_leave(
        draft(
            start_date=date(2026, 11, 25),
            end_date=date(2026, 12, 16),
            duration_days=Decimal("16"),
        ),
        context(leave_balance={LeaveType.ANNUAL: Decimal("20")}),
    )
    assert "R-LV-06" in failed(report)


def test_notice_period_is_warning_not_block() -> None:
    report = validate_leave(
        draft(
            start_date=date(2026, 11, 25),
            end_date=date(2026, 12, 8),
            duration_days=Decimal("10"),
            handover_actor_id="10020",
        ),
        context(leave_balance={LeaveType.ANNUAL: Decimal("20")}),
    )
    assert "R-LV-07" in failed(report)
    assert report.submittable is True
    assert [item.rule_code for item in report.warnings] == ["R-LV-07"]


def test_sick_leave_needs_attachment() -> None:
    report = validate_leave(
        draft(
            leave_type=LeaveType.SICK,
            start_date=date(2026, 11, 30),
            end_date=date(2026, 12, 1),
            duration_days=Decimal("2"),
            reason="发烧",
        ),
        context(),
    )
    assert "R-LV-08" in failed(report)


def test_sick_leave_with_attachment_passes() -> None:
    report = validate_leave(
        draft(
            leave_type=LeaveType.SICK,
            start_date=date(2026, 11, 30),
            end_date=date(2026, 12, 1),
            duration_days=Decimal("2"),
            reason="发烧",
            attachment_ids=["att-1"],
        ),
        context(),
    )
    assert "R-LV-08" not in failed(report)
    assert report.submittable is True


def test_long_leave_needs_handover() -> None:
    report = validate_leave(
        draft(
            start_date=date(2026, 12, 2),
            end_date=date(2026, 12, 7),
            duration_days=Decimal("4"),
        ),
        context(),
    )
    assert "R-LV-09" in failed(report)


def test_handover_satisfied() -> None:
    report = validate_leave(
        draft(
            start_date=date(2026, 12, 2),
            end_date=date(2026, 12, 7),
            duration_days=Decimal("4"),
            handover_actor_id="10020",
        ),
        context(),
    )
    assert "R-LV-09" not in failed(report)
    assert report.submittable is True


def test_approval_chain_by_duration() -> None:
    one = validate_leave(
        draft(
            start_date=date(2026, 12, 2),
            end_date=date(2026, 12, 2),
            duration_days=Decimal("1"),
        ),
        context(),
    )
    assert [node.role for node in one.approval_chain] == ["直属主管"]

    two = validate_leave(draft(), context())
    assert [node.role for node in two.approval_chain] == ["直属主管", "部门负责人"]

    four = validate_leave(
        draft(
            start_date=date(2026, 12, 2),
            end_date=date(2026, 12, 7),
            duration_days=Decimal("4"),
            handover_actor_id="10020",
        ),
        context(),
    )
    assert [node.role for node in four.approval_chain] == [
        "直属主管",
        "部门负责人",
        "HR",
    ]


def test_project_min_staffing_blocked() -> None:
    report = validate_leave(
        draft(),
        context(project_on_leave={"2026-12-02": 1}),
    )
    assert "R-LV-11" in failed(report)


def test_duty_period_blocked() -> None:
    report = validate_leave(
        draft(),
        context(
            duty_periods=[
                DateRange(
                    start=date(2026, 12, 2),
                    end=date(2026, 12, 3),
                    reason="台风值守",
                )
            ]
        ),
    )
    assert "R-LV-12" in failed(report)


def test_shift_conflict_blocked() -> None:
    report = validate_leave(
        draft(),
        context(
            shift_conflicts=[DateRange(start=date(2026, 12, 2), end=date(2026, 12, 2))]
        ),
    )
    assert "R-LV-13" in failed(report)


def test_reason_required_for_personal_leave() -> None:
    report = validate_leave(
        draft(
            leave_type=LeaveType.PERSONAL,
            start_date=date(2026, 11, 30),
            end_date=date(2026, 11, 30),
            duration_days=Decimal("1"),
            reason=None,
        ),
        context(),
    )
    assert "R-LV-00" in failed(report)


def test_cross_weekend_duration() -> None:
    report = validate_leave(
        draft(
            start_date=date(2026, 11, 27),
            end_date=date(2026, 11, 30),
            duration_days=Decimal("2"),
        ),
        context(),
    )
    assert report.computed_duration == Decimal("2")
    assert report.submittable is True


def test_holiday_blocks_start_date() -> None:
    report = validate_leave(
        draft(
            start_date=date(2026, 12, 2),
            end_date=date(2026, 12, 3),
            duration_days=Decimal("1"),
        ),
        context(calendar=WorkCalendar(holidays=[date(2026, 12, 2)])),
    )
    assert "R-LV-02" in failed(report)


def test_reversed_dates_blocked() -> None:
    report = validate_leave(
        draft(
            start_date=date(2026, 12, 2),
            end_date=date(2026, 11, 30),
            duration_days=Decimal("0"),
        ),
        context(),
    )
    assert "R-LV-02" in failed(report)
    assert "R-LV-03" in failed(report)


def test_date_evidence_blocks_hallucination() -> None:
    report = validate_leave(
        draft(),
        context(source_text="请三天年假"),
    )
    assert "R-LV-14" in failed(report)


def test_date_evidence_allows_relative_expression() -> None:
    report = validate_leave(
        draft(),
        context(source_text="下周三请两天年假"),
    )
    assert "R-LV-14" not in failed(report)


def test_half_day_evidence_blocks_guessed_period() -> None:
    report = validate_leave(
        draft(
            start_date=date(2026, 12, 2),
            end_date=date(2026, 12, 2),
            start_period=DayPeriod.AM,
            end_period=DayPeriod.AM,
            duration_days=Decimal("0.5"),
        ),
        context(source_text="下周三请半天年假"),
    )
    assert "R-LV-15" in failed(report)


def test_half_day_evidence_allows_explicit_period() -> None:
    report = validate_leave(
        draft(
            start_date=date(2026, 11, 25),
            end_date=date(2026, 11, 25),
            start_period=DayPeriod.AM,
            end_period=DayPeriod.AM,
            duration_days=Decimal("0.5"),
        ),
        context(source_text="明天上午请半天年假"),
    )
    assert "R-LV-15" not in failed(report)


def test_retroactive_evidence_blocks_guess() -> None:
    report = validate_leave(
        draft(
            start_date=date(2026, 11, 20),
            end_date=date(2026, 11, 20),
            duration_days=Decimal("1"),
            retroactive=True,
            reason="补请",
        ),
        context(source_text="上周五请一天年假"),
    )
    assert "R-LV-16" in failed(report)


def test_retroactive_evidence_allows_explicit() -> None:
    report = validate_leave(
        draft(
            start_date=date(2026, 11, 20),
            end_date=date(2026, 11, 20),
            duration_days=Decimal("1"),
            retroactive=True,
            reason="补请",
        ),
        context(source_text="上周五请一天年假，补请"),
    )
    assert "R-LV-16" not in failed(report)


def test_handover_must_come_from_directory() -> None:
    report = validate_leave(
        draft(
            start_date=date(2026, 12, 2),
            end_date=date(2026, 12, 7),
            duration_days=Decimal("4"),
            handover_actor_id="99999",
        ),
        context(
            source_text="下周三请四天年假，交接给李四",
            directory={"李四": "10020"},
        ),
    )
    assert "R-LV-17" in failed(report)


def test_attachments_must_be_uploaded() -> None:
    report = validate_leave(
        draft(
            leave_type=LeaveType.SICK,
            start_date=date(2026, 12, 2),
            end_date=date(2026, 12, 4),
            duration_days=Decimal("3"),
            reason="发烧",
            attachment_ids=["att-2"],
        ),
        context(
            source_text="下周三请三天病假，发烧，附件已上传",
            attachments=["att-1"],
        ),
    )
    assert "R-LV-17" in failed(report)
