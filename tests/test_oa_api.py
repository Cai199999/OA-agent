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


def test_meeting_draft_submit_approve() -> None:
    context = {
        "now": "2026-11-24T09:00:00+08:00",
        "timezone": "Asia/Shanghai",
        "binding": {
            "employee_no": "E3001",
            "dept_id": "物业综合部",
            "position_id": "综合主管",
            "project_id": "P-3",
            "approver_actor_id": "30010",
            "dept_head_actor_id": "30011",
            "hr_actor_id": "30012",
            "hr_head_actor_id": "30013",
            "leader_actor_id": "30014",
            "clearance": "INTERNAL",
        },
        "rooms": [
            {
                "name": "3号楼会议室",
                "capacity": 8,
                "equipment": ["投影"],
                "project_id": "P-3",
            }
        ],
        "source_text": "明天上午 10 点到 11 点，3 号楼会议室，5 人，要投影",
    }
    draft = {
        "room_name": "3号楼会议室",
        "meeting_date": "2026-11-26",
        "start_time": "10:00:00",
        "end_time": "11:00:00",
        "attendees": 5,
        "equipment": ["投影"],
        "project_id": "P-3",
    }
    created = client.post(
        "/api/v1/oa/drafts",
        json={
            "actorId": "30001",
            "formType": "MEETING",
            "draft": draft,
            "context": context,
        },
    )
    assert created.status_code == 200
    body = created.json()["data"]
    assert body["formType"] == "MEETING"
    assert body["submittable"] is True

    submitted = client.post(
        f"/api/v1/oa/drafts/{body['draftNo']}/submit",
        json={"clientTaskId": "meeting-api-1", "confirmed": True},
    )
    request = submitted.json()["data"]
    assert request["requestNo"].startswith("MT-")
    assert request["status"] == "PENDING_APPROVAL"

    first = client.post(
        f"/api/v1/oa/requests/{request['requestNo']}/approve",
        json={"actorId": "30010", "comment": "同意"},
    )
    assert first.json()["data"]["status"] == "PENDING_APPROVAL"
    final = client.post(
        f"/api/v1/oa/requests/{request['requestNo']}/approve",
        json={"actorId": "30011", "comment": "同意"},
    )
    assert final.json()["data"]["status"] == "APPROVED"


def test_not_found() -> None:
    response = client.get("/api/v1/oa/requests/LV-NOT-EXIST")
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"
