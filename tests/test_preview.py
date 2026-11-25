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


def test_preview_index_and_templates() -> None:
    index = client.get("/preview")
    assert index.status_code == 200
    assert "单据预览" in index.text

    leave = client.get("/preview/templates/leave")
    assert leave.status_code == 200
    assert "请假申请单" in leave.text
    assert "年假" in leave.text

    contract = client.get("/preview/templates/contract")
    assert contract.status_code == 200
    assert "物业服务合同" in contract.text
    assert "甲方（委托方）" in contract.text


def test_draft_preview() -> None:
    case = next(c for c in load_cases(DATASET, "leave-40") if c.id == "leave-004")
    draft = LeaveDraft(**case.expected.fields)
    created = client.post(
        "/api/v1/oa/drafts",
        json={
            "actorId": "10001",
            "formType": "LEAVE",
            "draft": draft.model_dump(mode="json"),
            "context": case.context.model_dump(mode="json"),
        },
    )
    assert created.status_code == 200
    draft_no = created.json()["data"]["draftNo"]

    preview = client.get(f"/preview/drafts/{draft_no}")
    assert preview.status_code == 200
    assert "请假申请单" in preview.text
    assert "家里有事" in preview.text
    assert "审批链" in preview.text
