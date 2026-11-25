"""Canonical 任务持久化：跨请求/进程可恢复。"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from flow_agent.persistence.models import Base
from flow_agent.services.canonical_service import CanonicalService, CanonicalTask
from flow_agent.services.canonical_store import SqlCanonicalTaskStore
from flow_agent.services.identity import IdentityService
from flow_agent.services.request_service import RequestService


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


@pytest.fixture
def store(factory) -> SqlCanonicalTaskStore:
    return SqlCanonicalTaskStore(factory)


def test_put_get_and_find_by_confirmation_token(store) -> None:
    now = datetime.now(timezone.utc)
    task = CanonicalTask(
        task_id="oa_test_task",
        status="WAITING_CONFIRM",
        output={"draftNo": "DRF-1"},
        confirmation={"token": "tok-1", "title": "确认提交"},
        confirmation_token="tok-1",
        pending={"kind": "submit", "draftNo": "DRF-1"},
        actor_id="10002",
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(minutes=10),
        events=[{"seq": 1, "type": "STATUS_CHANGED", "status": "WAITING_CONFIRM"}],
    )
    store.put(task)

    loaded = store.get("oa_test_task")
    assert loaded is not None
    assert loaded.status == "WAITING_CONFIRM"
    assert loaded.output["draftNo"] == "DRF-1"
    assert loaded.confirmation_token == "tok-1"
    assert loaded.events[0]["status"] == "WAITING_CONFIRM"

    by_token = store.find_by_token("tok-1")
    assert by_token is not None
    assert by_token.task_id == "oa_test_task"
    assert store.find_by_token("missing") is None


def test_canonical_service_writes_final_task_to_sql_store(factory) -> None:
    IdentityService(factory).seed_defaults()
    store = SqlCanonicalTaskStore(factory)
    service = CanonicalService(
        request_service=RequestService(factory),
        store=store,
    )
    created = service.execute("oa.profile.get", {}, "10002")
    task_id = created["taskId"]
    assert created["status"] == "SUCCEEDED"

    # 新服务实例/新进程只靠 SQL store 也能恢复。
    reloaded = CanonicalService(
        request_service=RequestService(factory),
        store=SqlCanonicalTaskStore(factory),
    ).get_task(task_id)
    assert reloaded["status"] == "SUCCEEDED"
    assert reloaded["output"]["display_name"] == "物业普通员工"


def test_put_updates_existing_task(store) -> None:
    now = datetime.now(timezone.utc)
    task = CanonicalTask(
        task_id="oa_update", status="PENDING", created_at=now, updated_at=now
    )
    store.put(task)
    task.status = "SUCCEEDED"
    task.output = {"requestNo": "LV-1"}
    task.updated_at = now + timedelta(seconds=1)
    store.put(task)

    loaded = store.get("oa_update")
    assert loaded is not None
    assert loaded.status == "SUCCEEDED"
    assert loaded.output == {"requestNo": "LV-1"}
