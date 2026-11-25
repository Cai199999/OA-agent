from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from flow_agent.domain.leave.schema import LeaveDraft
from flow_agent.eval.dataset import load_cases
from flow_agent.persistence.models import Base, KnowledgeCard, OutboxEvent
from flow_agent.retrieval.service import RetrievalService
from flow_agent.services.outbox import OutboxWorker
from flow_agent.services.request_service import RequestService

DATASET = Path(__file__).resolve().parents[1] / "eval" / "datasets" / "v1"


@pytest.fixture
def factory():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    engine.dispose()


def _case(case_id: str):
    return next(case for case in load_cases(DATASET, "leave-40") if case.id == case_id)


class FakeNotifier:
    enabled = True

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[dict] = []

    def send(self, **kwargs) -> bool:
        self.calls.append(kwargs)
        return not self.fail


def test_notification_failure_is_retried_by_outbox(factory) -> None:
    case = _case("leave-004")
    service = RequestService(factory, notifier=FakeNotifier(fail=False))
    created = service.create_draft(
        LeaveDraft(**case.expected.fields), case.context, "10001"
    )
    submitted = service.submit(created["draftNo"], "outbox-retry", confirmed=True)
    service.approve(submitted["requestNo"], "10010", "同意")

    notifier = FakeNotifier(fail=True)
    worker = OutboxWorker(factory, notifier=notifier)
    first = worker.process_once()
    assert first["failed"] >= 1

    with factory() as session:
        event = session.execute(
            select(OutboxEvent).where(OutboxEvent.event_type == "request.decided")
        ).scalar_one()
        assert event.status == "PENDING"
        assert event.attempts == 1

    notifier.fail = False
    second = worker.process_once()
    assert second["processed"] >= 1
    with factory() as session:
        event = session.execute(
            select(OutboxEvent).where(OutboxEvent.event_type == "request.decided")
        ).scalar_one()
        assert event.status == "PROCESSED"


def test_approval_writes_outbox_and_knowledge_card(factory) -> None:
    case = _case("leave-004")
    service = RequestService(factory)
    draft = LeaveDraft(**case.expected.fields)
    created = service.create_draft(draft, case.context, "10001")
    submitted = service.submit(created["draftNo"], "outbox-1", confirmed=True)
    approved = service.approve(submitted["requestNo"], "10010", "同意")
    assert approved["status"] == "APPROVED"

    with factory() as session:
        pending = session.execute(
            select(func.count(OutboxEvent.id)).where(
                OutboxEvent.event_type == "request.decided"
            )
        ).scalar_one()
    assert pending == 1

    worker = OutboxWorker(factory)
    first = worker.process_once()
    second = worker.process_once()
    assert first["processed"] >= 1
    assert second["processed"] == 0

    with factory() as session:
        cards = session.execute(select(func.count(KnowledgeCard.id))).scalar_one()
        event = session.execute(
            select(OutboxEvent).where(OutboxEvent.event_type == "request.decided")
        ).scalar_one()
    assert cards == 1
    assert event.status == "PROCESSED"

    retrieval = RetrievalService(session_factory=factory)
    hits = retrieval.search("请假 家里有事 审批通过", "LEAVE")
    assert any(hit.source == "HISTORY" for hit in hits)
