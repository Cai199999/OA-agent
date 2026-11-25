from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from flow_agent.api.canonical import get_canonical_service
from flow_agent.domain.common.enums import DayPeriod, FormType, LeaveType
from flow_agent.extraction.leave import Prediction
from flow_agent.main import app
from flow_agent.persistence.models import Base
from flow_agent.services.canonical_service import CanonicalService
from flow_agent.services.request_service import RequestService

TOKEN = "test-internal-token"
client = TestClient(app)


class FakeExtractor:
    def extract(self, case):
        return Prediction(
            form_type=FormType.LEAVE,
            fields={
                "leave_type": LeaveType.PERSONAL,
                "start_date": date(2026, 11, 30),
                "end_date": date(2026, 11, 30),
                "start_period": DayPeriod.FULL,
                "end_period": DayPeriod.FULL,
                "duration_days": Decimal("1"),
                "reason": "家里有事",
                "handover_actor_id": None,
                "attachment_ids": [],
                "retroactive": False,
            },
            missing_fields=[],
            submittable=True,
        )


@pytest.fixture(autouse=True)
def _service():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    service = CanonicalService(
        request_service=RequestService(factory),
        extractor_factory=FakeExtractor,
    )
    app.dependency_overrides[get_canonical_service] = lambda: service
    yield service
    app.dependency_overrides.clear()
    engine.dispose()


def _headers(actor: str = "10001") -> dict[str, str]:
    return {"X-Internal-Token": TOKEN, "X-Actor-Id": actor}


def test_agent_card_is_public() -> None:
    response = client.get("/.well-known/agent-card.json")
    assert response.status_code == 200
    card = response.json()
    assert card["agentId"] == "oa-entry-agent"
    assert card["permissions"]["agentUse"] == "agent:oa-entry-agent:use"
    assert "internalToken" not in response.text


def test_manifest_requires_token() -> None:
    assert client.get("/agent/v1/manifest").status_code == 401
    response = client.get("/agent/v1/manifest", headers=_headers())
    assert response.status_code == 200
    assert response.json()["forms"]["personalInfo"]


def test_task_requires_token_and_actor() -> None:
    assert (
        client.post(
            "/agent/v1/tasks", json={"taskType": "oa.request.draft"}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/agent/v1/tasks",
            json={"taskType": "oa.request.draft"},
            headers={"X-Internal-Token": TOKEN},
        ).status_code
        == 401
    )


def test_draft_submit_confirm_via_http() -> None:
    draft = client.post(
        "/agent/v1/tasks",
        json={
            "taskType": "oa.request.draft",
            "input": {"text": "下周一请一天事假，家里有事"},
            "clientTaskId": "http-draft-1",
        },
        headers=_headers(),
    )
    assert draft.status_code == 200
    draft_body = draft.json()
    assert draft_body["status"] == "SUCCEEDED"
    draft_no = draft_body["output"]["draftNo"]

    pending = client.post(
        "/agent/v1/tasks",
        json={
            "taskType": "oa.request.submit",
            "input": {"draftNo": draft_no},
            "clientTaskId": "http-submit-1",
        },
        headers=_headers(),
    )
    assert pending.status_code == 200
    pending_body = pending.json()
    assert pending_body["status"] == "WAITING_CONFIRM"
    token = pending_body["confirmation"]["token"]

    confirmed = client.post(
        f"/agent/v1/tasks/{pending_body['taskId']}/confirm",
        json={"confirmationToken": token, "decision": "APPROVE"},
        headers=_headers(),
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "SUCCEEDED"
    request_no = confirmed.json()["output"]["requestNo"]

    queried = client.post(
        "/agent/v1/tasks",
        json={"taskType": "oa.request.query", "input": {"requestNo": request_no}},
        headers=_headers(),
    )
    assert queried.status_code == 200
    assert queried.json()["output"]["status"] == "PENDING_APPROVAL"
