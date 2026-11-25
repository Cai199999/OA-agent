from fastapi.testclient import TestClient

from flow_agent.main import app

client = TestClient(app)


def test_health() -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "UP"
    assert body["service"] == "flow-agent"


def test_ready_with_memory_sqlite() -> None:
    resp = client.get("/ready")
    assert resp.status_code == 200
    assert resp.json()["status"] == "UP"
    assert resp.json()["checks"]["db"] == "UP"


def test_root() -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.json()["stage"] == "S3"
