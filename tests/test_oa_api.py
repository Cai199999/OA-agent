from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from flow_agent.domain.leave.schema import LeaveDraft
from flow_agent.eval.dataset import load_cases
from flow_agent.main import app
from flow_agent.persistence.db import dispose_engine, get_engine
from flow_agent.persistence.models import Base

DATASET = Path(__file__).resolve().parents[1] / "eval" / "datasets" / "v1"
client = TestClient(app)


@pytest.fixture(autouse=True)
def _tables():
    dispose_engine()
    Base.metadata.create_all(get_engine())
    yield
    Base.metadata.drop_all(get_engine())
    dispose_engine()


def _payload(case_id: str) -> dict:
    case = next(c for c in load_cases(DATASET, "leave-40") if c.id == case_id)
    draft = LeaveDraft(**case.expected.fields)
    return {
        "actorId": "10001",
        "draft": draft.model_dump(mode="json"),
        "context": case.context.model_dump(mode="json"),
    }


def test_draft_submit_query_approve() -> None:
    created = client.post("/api/v1/oa/drafts", json=_payload("leave-004"))
    assert created.status_code == 200
    draft = created.json()["data"]
    assert draft["status"] == "DRAFT"
    assert draft["submittable"] is True
    draft_no = draft["draftNo"]

    unconfirmed = client.post(
        f"/api/v1/oa/drafts/{draft_no}/submit",
        json={"clientTaskId": "api-task-1", "confirmed": False},
    )
    assert unconfirmed.status_code == 409
    assert unconfirmed.json()["code"] == "NEED_CONFIRMATION"

    still_draft = client.get(f"/api/v1/oa/drafts/{draft_no}")
    assert still_draft.json()["data"]["status"] == "DRAFT"

    edited = client.patch(
        f"/api/v1/oa/drafts/{draft_no}",
        json={"actorId": "10001", "edits": {"reason": "改为家里急事"}},
    )
    assert edited.status_code == 200
    assert edited.json()["data"]["fields"]["reason"] == "改为家里急事"
    assert edited.json()["data"]["edits"][0]["originalValue"] == "家里有事"

    submitted = client.post(
        f"/api/v1/oa/drafts/{draft_no}/submit",
        json={"clientTaskId": "api-task-1", "confirmed": True},
    )
    assert submitted.status_code == 200
    request = submitted.json()["data"]
    assert request["status"] == "PENDING_APPROVAL"
    assert request["requestNo"]

    queried = client.get(f"/api/v1/oa/requests/{request['requestNo']}")
    assert queried.status_code == 200
    assert queried.json()["data"]["fields"]["leave_type"] == "PERSONAL"

    todos = client.get("/api/v1/oa/todos", params={"actorId": "10010"})
    assert todos.status_code == 200
    assert len(todos.json()["data"]) == 1

    approved = client.post(
        f"/api/v1/oa/requests/{request['requestNo']}/approve",
        json={"actorId": "10010", "comment": "同意"},
    )
    assert approved.status_code == 200
    assert approved.json()["data"]["status"] == "APPROVED"

    mine = client.get("/api/v1/oa/my-requests", params={"actorId": "10001"})
    assert mine.status_code == 200
    assert mine.json()["data"][0]["requestNo"] == request["requestNo"]


def test_rule_rejected_draft_cannot_submit() -> None:
    created = client.post("/api/v1/oa/drafts", json=_payload("leave-011"))
    draft = created.json()["data"]
    assert draft["submittable"] is False

    rejected = client.post(
        f"/api/v1/oa/drafts/{draft['draftNo']}/submit",
        json={"clientTaskId": "api-task-2", "confirmed": True},
    )
    assert rejected.status_code == 422
    assert rejected.json()["code"] == "RULE_REJECTED"


def test_not_found() -> None:
    response = client.get("/api/v1/oa/requests/LV-NOT-EXIST")
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"
