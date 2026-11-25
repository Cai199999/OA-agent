from flow_agent.domain.common.enums import DayPeriod, LeaveType
from flow_agent.extraction.leave import normalize_prediction


def test_normalize_aliases() -> None:
    prediction = normalize_prediction(
        {
            "form_type": "LEAVE",
            "fields": {
                "leave_type": "年假",
                "start_date": "2026-12-02",
                "end_date": "2026-12-02",
                "start_period": "上午",
                "end_period": "上午",
                "duration_days": "0.5",
                "reason": " 去办证 ",
                "handover_actor_id": "李四",
                "attachment_ids": "att-1",
                "retroactive": "false",
            },
            "missing_fields": [],
            "submittable": True,
        },
        directory={"李四": "10020"},
    )
    assert prediction.fields["leave_type"] == LeaveType.ANNUAL
    assert prediction.fields["start_period"] == DayPeriod.AM
    assert prediction.fields["duration_days"] == 0.5
    assert prediction.fields["reason"] == "去办证"
    assert prediction.fields["handover_actor_id"] == "10020"
    assert prediction.fields["attachment_ids"] == ["att-1"]
    assert prediction.fields["retroactive"] is False


def test_retroactive_reason_fallback_from_source() -> None:
    prediction = normalize_prediction(
        {
            "form_type": "LEAVE",
            "fields": {"retroactive": True, "reason": None},
            "submittable": True,
        },
        source_text="上周五请一天年假，补请",
    )
    assert prediction.fields["reason"] == "补请"


def test_retroactive_reason_not_invented_without_source() -> None:
    prediction = normalize_prediction(
        {
            "form_type": "LEAVE",
            "fields": {"retroactive": True, "reason": None},
            "submittable": True,
        },
        source_text="上周五请一天年假",
    )
    assert prediction.fields["reason"] is None
