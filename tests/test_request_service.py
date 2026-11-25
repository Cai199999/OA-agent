from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from flow_agent.common.errors import OaError
from flow_agent.domain.leave.schema import LeaveDraft
from flow_agent.eval.dataset import load_cases
from flow_agent.persistence.models import AuditLog, Base
from flow_agent.services.request_service import RequestService

DATASET = Path(__file__).resolve().parents[1] / "eval" / "datasets" / "v1"


def _case(case_id: str):
    return next(case for case in load_cases(DATASET, "leave-40") if case.id == case_id)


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


def _draft(case_id: str) -> tuple[LeaveDraft, object]:
    case = _case(case_id)
    return LeaveDraft(**case.expected.fields), case.context


def test_create_draft_persists_fields_evidence_validation(
    service: RequestService,
) -> None:
    draft, context = _draft("leave-004")
    view = service.create_draft(draft, context, "10001")

    assert view["status"] == "DRAFT"
    assert view["requestNo"] is None
    assert view["draftNo"].startswith("DRF-")
    assert view["submittable"] is True
    assert view["fields"]["leave_type"] == "PERSONAL"
    assert set(view["fields"]) == {item["fieldName"] for item in view["evidence"]}
    assert view["validation"]
    assert view["approvalChain"][0]["actor_id"] == "10010"
    assert view["workflow"] == []


def test_submit_requires_confirmation(service: RequestService) -> None:
    draft, context = _draft("leave-004")
    created = service.create_draft(draft, context, "10001")

    with pytest.raises(OaError) as exc:
        service.submit(created["draftNo"], "task-1", confirmed=False)
    assert exc.value.code == "NEED_CONFIRMATION"

    current = service.get(created["draftNo"])
    assert current["status"] == "DRAFT"
    assert current["workflow"] == []
    assert current["requestNo"] is None


def test_submit_creates_approval_chain_and_is_idempotent(
    service: RequestService,
) -> None:
    draft, context = _draft("leave-001")
    created = service.create_draft(draft, context, "10001")

    submitted = service.submit(created["draftNo"], "task-1", confirmed=True)
    assert submitted["status"] == "PENDING_APPROVAL"
    assert submitted["requestNo"].startswith("LV-")
    assert len(submitted["workflow"]) == 2
    assert submitted["workflow"][0]["actorId"] == "10010"
    assert submitted["workflow"][0]["status"] == "PENDING"
    assert submitted["actions"][0]["action"] == "SUBMIT"

    again = service.submit(created["draftNo"], "task-1", confirmed=True)
    assert again["requestNo"] == submitted["requestNo"]
    assert again["status"] == "PENDING_APPROVAL"


def test_idempotency_key_conflict(service: RequestService) -> None:
    first_draft, context = _draft("leave-004")
    first = service.create_draft(first_draft, context, "10001")
    service.submit(first["draftNo"], "same-key", confirmed=True)

    second_draft, context = _draft("leave-001")
    second = service.create_draft(second_draft, context, "10001")
    with pytest.raises(OaError) as exc:
        service.submit(second["draftNo"], "same-key", confirmed=True)
    assert exc.value.code == "IDEMPOTENCY_CONFLICT"


def test_two_level_approval(service: RequestService) -> None:
    draft, context = _draft("leave-001")
    created = service.create_draft(draft, context, "10001")
    submitted = service.submit(created["draftNo"], "task-2", confirmed=True)

    todos = service.list_todos("10010")
    assert len(todos) == 1
    assert todos[0]["requestNo"] == submitted["requestNo"]

    with pytest.raises(OaError) as exc:
        service.approve(submitted["requestNo"], "10011")
    assert exc.value.code == "FORBIDDEN"

    first = service.approve(submitted["requestNo"], "10010", "同意")
    assert first["status"] == "PENDING_APPROVAL"
    assert first["currentNodeSeq"] == 2
    assert first["workflow"][0]["status"] == "APPROVED"
    assert service.list_todos("10010") == []
    assert len(service.list_todos("10011")) == 1

    final = service.approve(submitted["requestNo"], "10011", "同意")
    assert final["status"] == "APPROVED"
    assert final["workflow"][1]["status"] == "APPROVED"
    assert final["actions"][-1]["action"] == "APPROVE"


def test_reject_requires_comment_and_is_terminal(service: RequestService) -> None:
    draft, context = _draft("leave-004")
    created = service.create_draft(draft, context, "10001")
    submitted = service.submit(created["draftNo"], "task-3", confirmed=True)

    with pytest.raises(OaError) as exc:
        service.reject(submitted["requestNo"], "10010")
    assert exc.value.code == "COMMENT_REQUIRED"

    rejected = service.reject(submitted["requestNo"], "10010", "材料不齐")
    assert rejected["status"] == "REJECTED"
    assert rejected["workflow"][0]["status"] == "REJECTED"
    assert rejected["actions"][-1]["action"] == "REJECT"


def test_return_and_resubmit(service: RequestService) -> None:
    draft, context = _draft("leave-004")
    created = service.create_draft(draft, context, "10001")
    submitted = service.submit(created["draftNo"], "task-4", confirmed=True)

    returned = service.return_for_revision(
        submitted["requestNo"], "10010", "补充交接人"
    )
    assert returned["status"] == "RETURNED"
    assert returned["workflow"][0]["status"] == "RETURNED"

    resubmitted = service.submit(created["draftNo"], "task-5", confirmed=True)
    assert resubmitted["status"] == "PENDING_APPROVAL"
    assert resubmitted["requestNo"] == submitted["requestNo"]
    assert resubmitted["workflow"][0]["status"] == "PENDING"


def test_cancel_only_applicant(service: RequestService) -> None:
    draft, context = _draft("leave-004")
    created = service.create_draft(draft, context, "10001")

    with pytest.raises(OaError) as exc:
        service.cancel(created["draftNo"], "99999")
    assert exc.value.code == "FORBIDDEN"

    cancelled = service.cancel(created["draftNo"], "10001", "不请了")
    assert cancelled["status"] == "CANCELLED"
    assert cancelled["actions"][-1]["action"] == "CANCEL"


def test_blocking_draft_cannot_submit(service: RequestService) -> None:
    draft, context = _draft("leave-011")
    created = service.create_draft(draft, context, "10001")
    assert created["submittable"] is False

    with pytest.raises(OaError) as exc:
        service.submit(created["draftNo"], "task-6", confirmed=True)
    assert exc.value.code == "RULE_REJECTED"

    current = service.get(created["draftNo"])
    assert current["status"] == "DRAFT"
    assert current["requestNo"] is None


def test_edit_draft_records_diff_and_revalidates(service: RequestService) -> None:
    draft, context = _draft("leave-004")
    created = service.create_draft(draft, context, "10001")

    edited = service.edit_draft(
        created["draftNo"],
        {"reason": "改为家里急事", "handover_actor_id": "10020"},
        "10001",
    )
    assert edited["fields"]["reason"] == "改为家里急事"
    assert edited["fields"]["handover_actor_id"] == "10020"
    assert edited["submittable"] is True
    diff = {item["fieldName"]: item for item in edited["edits"]}
    assert diff["reason"]["originalValue"] == "家里有事"
    assert diff["reason"]["editedValue"] == "改为家里急事"
    assert any(
        item["sourceType"] == "HUMAN" and item["fieldName"] == "reason"
        for item in edited["evidence"]
    )

    submitted = service.submit(created["draftNo"], "task-edit", confirmed=True)
    assert submitted["fields"]["reason"] == "改为家里急事"


def test_edit_draft_can_fix_blocking_field(service: RequestService) -> None:
    draft, context = _draft("leave-033")
    created = service.create_draft(draft, context, "10001")
    assert created["submittable"] is False

    edited = service.edit_draft(created["draftNo"], {"reason": "家里有事"}, "10001")
    assert edited["submittable"] is True
    assert "reason" in edited["fields"]


def test_edit_draft_permissions_and_status(service: RequestService) -> None:
    draft, context = _draft("leave-004")
    created = service.create_draft(draft, context, "10001")

    with pytest.raises(OaError) as exc:
        service.edit_draft(created["draftNo"], {"reason": "x"}, "99999")
    assert exc.value.code == "FORBIDDEN"

    with pytest.raises(OaError) as exc:
        service.edit_draft(created["draftNo"], {"unknown": "x"}, "10001")
    assert exc.value.code == "FIELD_NOT_EDITABLE"

    submitted = service.submit(created["draftNo"], "task-edit-2", confirmed=True)
    with pytest.raises(OaError) as exc:
        service.edit_draft(submitted["requestNo"], {"reason": "x"}, "10001")
    assert exc.value.code == "INVALID_STATUS"


def test_request_numbers_are_unique(service: RequestService) -> None:
    numbers = []
    for index in range(2):
        draft, context = _draft("leave-004")
        created = service.create_draft(draft, context, "10001")
        submitted = service.submit(
            created["draftNo"], f"task-num-{index}", confirmed=True
        )
        numbers.append(submitted["requestNo"])
    assert len(set(numbers)) == 2
    assert all(number.startswith("LV-") for number in numbers)


def test_audit_log_written(service: RequestService) -> None:
    draft, context = _draft("leave-004")
    created = service.create_draft(draft, context, "10001")
    service.submit(created["draftNo"], "task-7", confirmed=True)

    with service.session_factory() as session:
        actions = session.execute(select(AuditLog.action)).scalars().all()
    assert "CREATE_DRAFT" in actions
    assert "SUBMIT" in actions
