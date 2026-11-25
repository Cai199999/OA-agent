from datetime import date
from decimal import Decimal
from pathlib import Path

from flow_agent.domain.common.enums import (
    DayPeriod,
    FormType,
    LeaveType,
    SecurityLevel,
    Urgency,
)
from flow_agent.eval.dataset import load_cases, load_matter_cases
from flow_agent.extraction.leave import Prediction
from flow_agent.extraction.postprocess import (
    explicit_duration,
    postprocess_matter,
    postprocess_prediction,
)

DATASET = Path(__file__).resolve().parents[1] / "eval" / "datasets" / "v1"


def _case(case_id: str):
    return next(case for case in load_cases(DATASET, "leave-40") if case.id == case_id)


def _matter_case(case_id: str):
    return next(
        case for case in load_matter_cases(DATASET, "matter-40") if case.id == case_id
    )


def _prediction(**fields) -> Prediction:
    data = {
        "leave_type": LeaveType.ANNUAL,
        "start_date": None,
        "end_date": None,
        "start_period": DayPeriod.FULL,
        "end_period": DayPeriod.FULL,
        "duration_days": None,
        "reason": None,
        "handover_actor_id": None,
        "attachment_ids": [],
        "retroactive": False,
    }
    data.update(fields)
    return Prediction(
        form_type=FormType.LEAVE,
        fields=data,
        missing_fields=[],
        submittable=False,
    )


def test_explicit_duration_parsing() -> None:
    assert explicit_duration("请三天年假") == Decimal("3")
    assert explicit_duration("请 15 天陪产假") == Decimal("15")
    assert explicit_duration("请两天年假") == Decimal("2")
    assert explicit_duration("请半天年假") == Decimal("0.5")
    assert explicit_duration("从 12 月 2 日请到 11 月 30 日") is None


def test_explicit_days_recompute_end_date() -> None:
    case = _case("leave-026")
    result = postprocess_prediction(
        _prediction(
            leave_type=LeaveType.PATERNITY,
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 15),
            duration_days=Decimal("11"),
            handover_actor_id="10021",
        ),
        case,
    )
    assert result.fields["duration_days"] == Decimal("15")
    assert result.fields["end_date"] == date(2026, 12, 21)


def test_cross_weekend_days() -> None:
    case = _case("leave-031")
    result = postprocess_prediction(
        _prediction(
            start_date=date(2026, 11, 27),
            end_date=date(2026, 11, 30),
            duration_days=Decimal("2"),
        ),
        case,
    )
    assert result.fields["duration_days"] == Decimal("2")
    assert result.fields["end_date"] == date(2026, 11, 30)


def test_holiday_start_recomputes_from_workdays() -> None:
    case = _case("leave-030")
    result = postprocess_prediction(
        _prediction(
            start_date=date(2026, 12, 2),
            end_date=date(2026, 12, 3),
            duration_days=Decimal("2"),
        ),
        case,
    )
    assert result.fields["duration_days"] == Decimal("1")


def test_reversed_range_becomes_zero() -> None:
    case = _case("leave-036")
    result = postprocess_prediction(
        _prediction(
            start_date=date(2026, 12, 2),
            end_date=date(2026, 11, 30),
            duration_days=Decimal("4"),
        ),
        case,
    )
    assert result.fields["duration_days"] == Decimal("0")


def test_retroactive_without_evidence_is_corrected() -> None:
    case = _case("leave-013")
    result = postprocess_prediction(
        _prediction(
            start_date=date(2026, 11, 20),
            end_date=date(2026, 11, 20),
            duration_days=Decimal("1"),
            retroactive=True,
        ),
        case,
    )
    assert result.fields["retroactive"] is False


def test_retroactive_with_evidence_stays_true() -> None:
    case = _case("leave-014")
    result = postprocess_prediction(
        _prediction(
            start_date=date(2026, 11, 20),
            end_date=date(2026, 11, 20),
            duration_days=Decimal("1"),
            retroactive=True,
        ),
        case,
    )
    assert result.fields["retroactive"] is True


def test_matter_title_override_from_source() -> None:
    case = _matter_case("matter-028")
    prediction = Prediction(
        form_type=FormType.MATTER,
        fields={"title": "关于停水的通知"},
        submittable=True,
    )
    result = postprocess_matter(prediction, case)
    assert result.fields["title"] == "停水"


def test_matter_urgency_and_security_from_source() -> None:
    emergency = postprocess_matter(
        Prediction(form_type=FormType.MATTER, fields={"urgency": Urgency.URGENT}),
        _matter_case("matter-013"),
    )
    assert emergency.fields["urgency"] == Urgency.EMERGENCY

    secret = postprocess_matter(
        Prediction(
            form_type=FormType.MATTER,
            fields={"security_level": SecurityLevel.INTERNAL},
        ),
        _matter_case("matter-032"),
    )
    assert secret.fields["security_level"] == SecurityLevel.SECRET


def test_half_day_keeps_same_day() -> None:
    case = _case("leave-002")
    result = postprocess_prediction(
        _prediction(
            start_date=date(2026, 11, 25),
            end_date=date(2026, 11, 25),
            start_period=DayPeriod.AM,
            end_period=DayPeriod.AM,
            duration_days=Decimal("0.5"),
        ),
        case,
    )
    assert result.fields["duration_days"] == Decimal("0.5")
    assert result.fields["end_date"] == date(2026, 11, 25)
