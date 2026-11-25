"""OA → 底座站内通知：提交、逐级审批、终态通知。"""

from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from flow_agent.domain.leave.schema import LeaveDraft
from flow_agent.eval.dataset import load_cases
from flow_agent.persistence.models import Base
from flow_agent.services.request_service import RequestService

DATASET = Path(__file__).resolve().parents[1] / "eval" / "datasets" / "v1"


class FakeNotifier:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def send(self, **kwargs) -> bool:
        self.calls.append(kwargs)
        return True


@pytest.fixture
def setup():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    notifier = FakeNotifier()
    service = RequestService(factory, notifier=notifier)
    case = next(
        case for case in load_cases(DATASET, "leave-40") if case.id == "leave-001"
    )
    yield service, notifier, LeaveDraft(**case.expected.fields), case.context
    engine.dispose()


def test_submit_and_two_level_approval_notify_each_node(setup) -> None:
    service, notifier, draft, context = setup
    created = service.create_draft(draft, context, "10001")
    submitted = service.submit(created["draftNo"], "notify-1", confirmed=True)

    assert [call["recipient_actor_id"] for call in notifier.calls] == ["10010"]
    first = notifier.calls[0]
    assert first["category"] == "OA_TODO"
    assert first["biz_id"] == submitted["requestNo"]
    assert first["dedup_key"].endswith(":1")

    service.approve(submitted["requestNo"], "10010", "同意")
    assert [call["recipient_actor_id"] for call in notifier.calls] == ["10010", "10011"]
    assert notifier.calls[1]["dedup_key"].endswith(":2")

    approved = service.approve(submitted["requestNo"], "10011", "同意")
    assert approved["status"] == "APPROVED"
    assert [call["recipient_actor_id"] for call in notifier.calls] == [
        "10010",
        "10011",
        "10001",
    ]
    result = notifier.calls[2]
    assert result["category"] == "OA_RESULT"
    assert "已通过" in result["content"]
    assert result["link_url"].endswith("/preview/requests/" + submitted["requestNo"])


def test_reject_notifies_applicant_with_comment(setup) -> None:
    service, notifier, draft, context = setup
    created = service.create_draft(draft, context, "10001")
    submitted = service.submit(created["draftNo"], "notify-2", confirmed=True)

    service.reject(submitted["requestNo"], "10010", "材料不齐")
    result = notifier.calls[-1]
    assert result["recipient_actor_id"] == "10001"
    assert result["category"] == "OA_RESULT"
    assert "已驳回" in result["content"]
    assert "材料不齐" in result["content"]
