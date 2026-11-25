"""身份矩阵：层级账号、本地绑定、工作台渲染。"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from flow_agent.api import workbench
from flow_agent.domain.common.enums import SecurityLevel
from flow_agent.main import app
from flow_agent.persistence.db import dispose_engine, get_engine
from flow_agent.persistence.models import Base
from flow_agent.services.identity import IdentityService


@pytest.fixture
def tables():
    dispose_engine()
    Base.metadata.create_all(get_engine())
    yield
    Base.metadata.drop_all(get_engine())
    dispose_engine()


@pytest.fixture
def identity() -> IdentityService:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    service = IdentityService(factory)
    assert service.seed_defaults() == 13
    yield service
    engine.dispose()


def test_seed_matrix_levels(identity: IdentityService) -> None:
    bindings = {item["actorId"]: item for item in identity.list_bindings()}
    assert set(bindings) == {
        "10001",
        "10002",
        "10003",
        "10004",
        "10005",
        "20002",
        "20003",
        "20004",
        "30010",
        "30011",
        "30012",
        "30013",
        "30014",
    }
    assert bindings["10001"]["businessRoles"] == ["ADMIN", "OA_ADMIN"]
    assert bindings["10002"]["businessRoles"] == ["PROPERTY_STAFF", "OA_APPLICANT"]
    assert bindings["10003"]["businessRoles"] == ["TENANT", "OA_APPLICANT"]
    # 同一层级可以挂多个人：10002/10004 都是普通员工，10003/10005 都是租户。
    assert bindings["10004"]["businessRoles"] == bindings["10002"]["businessRoles"]
    assert bindings["10005"]["businessRoles"] == bindings["10003"]["businessRoles"]
    assert bindings["20002"]["businessRoles"] == ["PROPERTY_SENIOR", "OA_APPROVER"]
    assert bindings["20003"]["businessRoles"] == ["CONTRACTOR"]
    assert bindings["20004"]["businessRoles"] == ["SUPERVISOR"]


def test_employee_binding_drives_approval_chain(identity: IdentityService) -> None:
    worker = identity.employee_binding("10002")
    assert worker.employee_no == "E1002"
    assert worker.dept_id == "客服部"
    assert worker.project_id == "P-3"
    assert worker.approver_actor_id == "20002"
    assert worker.clearance == SecurityLevel.INTERNAL

    tenant = identity.employee_binding("10003")
    assert tenant.clearance == SecurityLevel.PUBLIC

    admin = identity.employee_binding("10001")
    assert admin.clearance == SecurityLevel.SECRET


def test_binding_is_idempotent_and_updatable(identity: IdentityService) -> None:
    assert identity.seed_defaults() == 0
    updated = identity.bind(
        "10002", {"display_name": "客服小李", "position_id": "客服主管"}
    )
    assert updated["display_name"] == "客服小李"
    assert updated["businessRoles"] == ["PROPERTY_STAFF", "OA_APPLICANT"]
    assert identity.profile("10002")["position_id"] == "客服主管"


def test_workbench_renders_identity_switch(tables) -> None:
    client = TestClient(app)
    with client:
        response = client.get("/workbench", params={"actorId": "20002"})
    assert response.status_code == 200
    text = response.text
    assert "OA 审批工作台" in text
    assert "物业高级员工" in text
    assert "20002" in text
    assert "我的待办" in text


def test_workbench_auth_mode_requires_base_login(monkeypatch) -> None:
    monkeypatch.setattr(workbench, "_auth_enabled", lambda: True)
    client = TestClient(app)
    with client:
        response = client.get("/workbench", params={"actorId": "20002"})
    assert response.status_code == 200
    assert 'name="username"' in response.text
    assert "使用底座账号登录" in response.text


def test_workbench_identity_comes_from_base_session(monkeypatch) -> None:
    monkeypatch.setattr(workbench, "_auth_enabled", lambda: True)
    monkeypatch.setattr(
        workbench,
        "_base_me",
        lambda token: {
            "actorId": "10002",
            "displayName": "物业普通员工",
            "roles": ["WORKER"],
        },
    )
    request = SimpleNamespace(cookies={workbench.COOKIE_NAME: "fake-jwt"})
    actor, user, can_switch = workbench._request_identity(request, "30010")
    assert actor == "10002"
    assert user["displayName"] == "物业普通员工"
    assert can_switch is False

    # 底座 ADMIN 可切换演示身份；非管理员忽略请求里的 actorId。
    monkeypatch.setattr(
        workbench,
        "_base_me",
        lambda token: {"actorId": "10001", "roles": ["ADMIN"]},
    )
    actor, _, can_switch = workbench._request_identity(request, "30010")
    assert actor == "30010"
    assert can_switch is True
