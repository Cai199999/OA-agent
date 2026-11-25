from datetime import date, datetime, time, timezone
from decimal import Decimal

from flow_agent.domain.common.enums import (
    PurchaseType,
    SealType,
    SecurityLevel,
    Urgency,
)
from flow_agent.domain.leave.schema import EmployeeBinding
from flow_agent.domain.meeting.rules import validate_meeting
from flow_agent.domain.meeting.schema import (
    MeetingBooking,
    MeetingContext,
    MeetingDraft,
    MeetingRoom,
)
from flow_agent.domain.purchase.rules import validate_purchase
from flow_agent.domain.purchase.schema import PurchaseContext, PurchaseDraft
from flow_agent.domain.seal.rules import validate_seal
from flow_agent.domain.seal.schema import SealContext, SealDraft

BINDING = EmployeeBinding(
    employee_no="E3001",
    dept_id="物业综合部",
    position_id="综合主管",
    project_id="P-3",
    approver_actor_id="30010",
    dept_head_actor_id="30011",
    hr_actor_id="30012",
    hr_head_actor_id="30013",
    leader_actor_id="30014",
    clearance=SecurityLevel.INTERNAL,
)


def meeting_context(**overrides) -> MeetingContext:
    data = {
        "now": datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc),
        "binding": BINDING,
        "rooms": [
            MeetingRoom(
                name="3号楼会议室",
                capacity=8,
                equipment=["投影", "白板"],
                project_id="P-3",
            ),
            MeetingRoom(
                name="区域会议室",
                capacity=20,
                equipment=["视频", "投影"],
                project_id=None,
            ),
        ],
        "bookings": [
            MeetingBooking(
                room_name="3号楼会议室",
                meeting_date=date(2026, 11, 25),
                start_time=time(14, 0),
                end_time=time(16, 0),
            )
        ],
        "source_text": "明天上午 10 点到 11 点，3 号楼会议室，5 人，要投影",
    }
    data.update(overrides)
    return MeetingContext(**data)


def meeting_draft(**overrides) -> MeetingDraft:
    data = {
        "room_name": "3号楼会议室",
        "meeting_date": date(2026, 11, 26),
        "start_time": time(10, 0),
        "end_time": time(11, 0),
        "attendees": 5,
        "equipment": ["投影"],
        "project_id": "P-3",
    }
    data.update(overrides)
    return MeetingDraft(**data)


def seal_context(**overrides) -> SealContext:
    data = {
        "now": datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc),
        "binding": BINDING,
        "allowed_seal_types": [SealType.OFFICIAL, SealType.CONTRACT],
        "max_copies": 5,
        "source_text": "把这份合同盖章，公章，两份",
    }
    data.update(overrides)
    return SealContext(**data)


def seal_draft(**overrides) -> SealDraft:
    data = {
        "seal_type": SealType.OFFICIAL,
        "document_name": "项目服务合同",
        "copies": 2,
        "purpose": "对外签署",
    }
    data.update(overrides)
    return SealDraft(**data)


def purchase_context(**overrides) -> PurchaseContext:
    data = {
        "now": datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc),
        "binding": BINDING,
        "budget_limits": {"MAINT": Decimal("10000"), "IT": Decimal("5000")},
        "approved_suppliers": ["甲公司", "乙公司"],
        "quote_threshold": Decimal("5000"),
        "source_text": "采购两台服务器，预算 4000，供应商甲公司",
    }
    data.update(overrides)
    return PurchaseContext(**data)


def purchase_draft(**overrides) -> PurchaseDraft:
    data = {
        "purchase_type": PurchaseType.PURCHASE,
        "item": "服务器",
        "amount": Decimal("4000"),
        "supplier": "甲公司",
        "budget_code": "IT",
        "project_id": "P-3",
        "quote_count": 0,
    }
    data.update(overrides)
    return PurchaseDraft(**data)


def test_meeting_happy_path() -> None:
    report = validate_meeting(meeting_draft(), meeting_context())
    assert report.submittable is True
    assert [node.role for node in report.approval_chain] == ["直属主管", "部门负责人"]


def test_meeting_capacity_and_equipment() -> None:
    assert (
        "R-MT-03"
        in validate_meeting(meeting_draft(attendees=10), meeting_context()).failed_codes
    )
    assert (
        "R-MT-04"
        in validate_meeting(
            meeting_draft(equipment=["视频"]), meeting_context()
        ).failed_codes
    )


def test_meeting_conflict_and_project() -> None:
    assert (
        "R-MT-05"
        in validate_meeting(
            meeting_draft(
                meeting_date=date(2026, 11, 25),
                start_time=time(15, 0),
                end_time=time(16, 0),
            ),
            meeting_context(),
        ).failed_codes
    )
    binding = BINDING.model_copy(update={"project_id": "P-4"})
    assert (
        "R-MT-07"
        in validate_meeting(
            meeting_draft(project_id=None), meeting_context(binding=binding)
        ).failed_codes
    )


def test_meeting_time_order_and_past() -> None:
    assert (
        "R-MT-01"
        in validate_meeting(
            meeting_draft(start_time=time(12, 0), end_time=time(11, 0)),
            meeting_context(),
        ).failed_codes
    )
    assert (
        "R-MT-06"
        in validate_meeting(
            meeting_draft(meeting_date=date(2026, 11, 20)),
            meeting_context(),
        ).failed_codes
    )


def test_seal_happy_and_permissions() -> None:
    assert validate_seal(seal_draft(), seal_context()).submittable is True
    assert (
        "R-SZ-01"
        in validate_seal(
            seal_draft(seal_type=SealType.FINANCE), seal_context()
        ).failed_codes
    )
    assert "R-SZ-02" in validate_seal(seal_draft(copies=6), seal_context()).failed_codes


def test_seal_outbound_and_contract_number() -> None:
    assert (
        "R-SZ-03"
        in validate_seal(
            seal_draft(outbound=True, destination=None), seal_context()
        ).failed_codes
    )
    assert (
        "R-SZ-04"
        in validate_seal(
            seal_draft(seal_type=SealType.CONTRACT, contract_no=None),
            seal_context(),
        ).failed_codes
    )


def test_purchase_happy_and_threshold() -> None:
    assert validate_purchase(purchase_draft(), purchase_context()).submittable is True
    assert (
        "R-CG-02"
        in validate_purchase(
            purchase_draft(amount=Decimal("6000"), quote_count=1),
            purchase_context(),
        ).failed_codes
    )


def test_purchase_supplier_budget_emergency() -> None:
    assert (
        "R-CG-03"
        in validate_purchase(
            purchase_draft(supplier="丙公司"), purchase_context()
        ).failed_codes
    )
    assert (
        "R-CG-05"
        in validate_purchase(
            purchase_draft(amount=Decimal("6000"), budget_code="IT", quote_count=2),
            purchase_context(),
        ).failed_codes
    )
    assert (
        "R-CG-04"
        in validate_purchase(
            purchase_draft(emergency=True, reason=None), purchase_context()
        ).failed_codes
    )
