from datetime import date, datetime, time, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from flow_agent.domain.common.enums import PurchaseType, SealType, SecurityLevel
from flow_agent.domain.leave.schema import EmployeeBinding
from flow_agent.domain.meeting.schema import MeetingContext, MeetingDraft, MeetingRoom
from flow_agent.domain.purchase.schema import PurchaseContext, PurchaseDraft
from flow_agent.domain.seal.schema import SealContext, SealDraft
from flow_agent.persistence.models import Base
from flow_agent.services.request_service import RequestService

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


@pytest.fixture
def service() -> RequestService:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield RequestService(factory)
    engine.dispose()


def test_meeting_submit_and_two_level_approval(service: RequestService) -> None:
    context = MeetingContext(
        now=datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc),
        binding=BINDING,
        rooms=[
            MeetingRoom(
                name="3号楼会议室",
                capacity=8,
                equipment=["投影"],
                project_id="P-3",
            )
        ],
        source_text="明天上午 10 点到 11 点，3 号楼会议室，5 人，要投影",
    )
    draft = MeetingDraft(
        room_name="3号楼会议室",
        meeting_date=date(2026, 11, 26),
        start_time=time(10, 0),
        end_time=time(11, 0),
        attendees=5,
        equipment=["投影"],
        project_id="P-3",
    )
    created = service.create_draft(draft, context, "30001", form_type="MEETING")
    assert created["status"] == "DRAFT"
    assert created["fields"]["room_name"] == "3号楼会议室"
    assert set(created["fields"]) == {item["fieldName"] for item in created["evidence"]}

    submitted = service.submit(created["draftNo"], "meeting-1", confirmed=True)
    assert submitted["status"] == "PENDING_APPROVAL"
    assert submitted["requestNo"].startswith("MT-")
    assert len(submitted["workflow"]) == 2
    assert len(service.list_todos("30010")) == 1

    first = service.approve(submitted["requestNo"], "30010", "同意")
    assert first["status"] == "PENDING_APPROVAL"
    assert service.list_todos("30010") == []
    assert len(service.list_todos("30011")) == 1
    final = service.approve(submitted["requestNo"], "30011", "同意")
    assert final["status"] == "APPROVED"


def test_seal_submit_and_approval(service: RequestService) -> None:
    context = SealContext(
        now=datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc),
        binding=BINDING,
        allowed_seal_types=[SealType.OFFICIAL, SealType.CONTRACT],
        max_copies=5,
        source_text="把这份合同盖章，公章，两份",
    )
    draft = SealDraft(
        seal_type=SealType.OFFICIAL,
        document_name="项目服务合同",
        copies=2,
        purpose="对外签署",
    )
    created = service.create_draft(draft, context, "30001", form_type="SEAL")
    submitted = service.submit(created["draftNo"], "seal-1", confirmed=True)
    assert submitted["requestNo"].startswith("SZ-")
    assert len(submitted["workflow"]) == 1
    final = service.approve(submitted["requestNo"], "30010", "同意")
    assert final["status"] == "APPROVED"


def test_purchase_submit_and_approval(service: RequestService) -> None:
    context = PurchaseContext(
        now=datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc),
        binding=BINDING,
        budget_limits={"IT": Decimal("5000")},
        approved_suppliers=["甲公司"],
        quote_threshold=Decimal("5000"),
        source_text="采购两台服务器，预算 4000，供应商甲公司",
    )
    draft = PurchaseDraft(
        purchase_type=PurchaseType.PURCHASE,
        item="服务器",
        amount=Decimal("4000"),
        supplier="甲公司",
        budget_code="IT",
        project_id="P-3",
    )
    created = service.create_draft(draft, context, "30001", form_type="PURCHASE")
    submitted = service.submit(created["draftNo"], "purchase-1", confirmed=True)
    assert submitted["requestNo"].startswith("CG-")
    final = service.approve(submitted["requestNo"], "30010", "同意")
    assert final["status"] == "APPROVED"
