from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from flow_agent.domain.common.enums import (
    DayPeriod,
    DocType,
    FormType,
    LeaveType,
    SecurityLevel,
    Urgency,
)
from flow_agent.common.errors import OaError
from flow_agent.extraction.leave import Prediction
from flow_agent.persistence.models import Base
from flow_agent.services.canonical_service import CanonicalService, CanonicalTask
from flow_agent.services.request_service import RequestService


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


class FakeNoticeExtractor:
    def extract(self, case):
        return Prediction(
            form_type=FormType.NOTICE,
            fields={
                "title": "3号楼停水通知",
                "scope": "PROJECT",
                "project_id": "P-3",
                "building": None,
                "valid_from": date(2026, 11, 25),
                "valid_to": date(2026, 11, 26),
                "channels": ["公告栏"],
                "content_summary": "周六上午停水请提前储水",
                "urgency": "NORMAL",
            },
            missing_fields=[],
            submittable=True,
        )


class FakeArchiveExtractor:
    def extract(self, case):
        return Prediction(
            form_type=FormType.ARCHIVE,
            fields={
                "file_name": "合同.pdf",
                "doc_type": "CONTRACT",
                "year": 2026,
                "security_level": "INTERNAL",
                "retention_years": 5,
                "project_id": "P-3",
                "keywords": ["合同"],
            },
            missing_fields=[],
            submittable=True,
        )


class FakeMatterExtractor:
    def extract(self, case):
        return Prediction(
            form_type=FormType.MATTER,
            fields={
                "doc_type": DocType.REQUEST,
                "title": "关于采购两台服务器的请示",
                "addressee": ["信息中心"],
                "cc": [],
                "security_level": SecurityLevel.INTERNAL,
                "urgency": Urgency.NORMAL,
                "project_id": "P-3",
                "reason": None,
                "doc_number": None,
            },
            missing_fields=[],
            submittable=True,
        )


class FakeMeetingExtractor:
    def extract(self, case):
        return Prediction(
            form_type=FormType.MEETING,
            fields={
                "room_name": "3号楼会议室",
                # 相对当前测试时间取未来一天，避免固定日期过期导致“过去时间”规则拦截。
                "meeting_date": case.now.date() + timedelta(days=1),
                "start_time": time(10, 0),
                "end_time": time(11, 0),
                "attendees": 5,
                "equipment": ["投影"],
                "project_id": "P-3",
                "purpose": None,
            },
            missing_fields=[],
            submittable=True,
        )


@pytest.fixture
def service() -> CanonicalService:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield CanonicalService(
        request_service=RequestService(factory),
        extractor_factory=FakeExtractor,
        matter_extractor_factory=FakeMatterExtractor,
        p2_extractor_factory=lambda domain: FakeMeetingExtractor(),
        p3_extractor_factory=lambda domain: (
            FakeNoticeExtractor() if domain == "NOTICE" else FakeArchiveExtractor()
        ),
    )
    engine.dispose()


def test_card_and_manifest(service: CanonicalService) -> None:
    card = service.card()
    assert card["agentId"] == "oa-entry-agent"
    assert any(
        item["capabilityId"] == "oa.request.draft" for item in card["capabilities"]
    )
    assert any(
        item["capabilityId"] == "oa.matter.draft" for item in card["capabilities"]
    )
    for capability in (
        "oa.meeting.draft",
        "oa.seal.draft",
        "oa.purchase.draft",
        "oa.knowledge.search",
        "oa.notice.draft",
        "oa.archive.draft",
        "oa.directory.query",
        "oa.dashboard.summary",
    ):
        assert any(item["capabilityId"] == capability for item in card["capabilities"])
    assert card["permissions"]["agentUse"] == "agent:oa-entry-agent:use"
    assert "internalToken" not in str(card)
    assert card["version"] == "1.1.0"
    skill_ids = {item["skillId"] for item in card["skills"]}
    assert {"oa.leave", "oa.matter", "oa.meeting", "oa.seal", "oa.purchase"} <= skill_ids
    assert "oa.workflow" in skill_ids and "oa.knowledge" in skill_ids

    manifest = service.manifest()
    assert manifest["version"] == "1.1.0"
    assert manifest["selection"]["strategy"] == "skill-first"
    assert {item["skillId"] for item in manifest["skills"]} == skill_ids
    assert manifest["forms"]["personalInfo"]["updateCapability"] == "oa.profile.bind"


def test_skill_id_validated_and_persisted(service: CanonicalService) -> None:
    view = service.execute(
        "oa.request.draft",
        {"text": "下周一请一天事假，家里有事"},
        "10001",
        skill_id="oa.leave",
    )

    assert view["status"] == "SUCCEEDED"
    assert view["skillId"] == "oa.leave"
    assert service.get_task(view["taskId"])["skillId"] == "oa.leave"


def test_unknown_skill_is_rejected(service: CanonicalService) -> None:
    with pytest.raises(OaError) as exc:
        service.execute(
            "oa.request.draft",
            {"text": "下周一请一天事假"},
            "10001",
            skill_id="oa.unknown",
        )

    assert exc.value.code == "SKILL_NOT_FOUND"
    assert exc.value.status_code == 404


def test_skill_task_mismatch_is_rejected(service: CanonicalService) -> None:
    with pytest.raises(OaError) as exc:
        service.execute(
            "oa.matter.draft",
            {"text": "写个请示"},
            "10001",
            skill_id="oa.leave",
        )

    assert exc.value.code == "SKILL_TASK_MISMATCH"
    assert exc.value.status_code == 400


def test_task_without_skill_remains_compatible(service: CanonicalService) -> None:
    view = service.execute(
        "oa.request.draft",
        {"text": "下周一请一天事假，家里有事"},
        "10001",
    )

    assert view["status"] == "SUCCEEDED"
    assert view["skillId"] is None


def test_draft_submit_confirm_and_query(service: CanonicalService) -> None:
    draft = service.execute(
        "oa.request.draft",
        {"text": "下周一请一天事假，家里有事"},
        "10001",
        "client-draft-1",
    )
    assert draft["status"] == "SUCCEEDED"
    assert draft["output"]["submittable"] is True
    assert draft["output"]["retrieval"]
    assert draft["output"]["previewUrl"].startswith("http")
    assert "/preview/drafts/" not in draft["output"]["summary"]
    draft_no = draft["output"]["draftNo"]

    again = service.execute(
        "oa.request.draft",
        {"text": "下周一请一天事假，家里有事"},
        "10001",
        "client-draft-1",
    )
    assert again["taskId"] == draft["taskId"]

    pending = service.execute(
        "oa.request.submit", {"draftNo": draft_no}, "10001", "client-submit-1"
    )
    assert pending["status"] == "WAITING_CONFIRM"
    assert pending["confirmation"]["title"]
    token = pending["confirmation"]["token"]
    assert token

    confirmed = service.confirm(pending["taskId"], token, "APPROVE", None, "10001")
    assert confirmed["status"] == "SUCCEEDED"
    request_no = confirmed["output"]["requestNo"]
    assert request_no

    queried = service.execute("oa.request.query", {"requestNo": request_no}, "10001")
    assert queried["status"] == "SUCCEEDED"
    assert queried["output"]["requestNo"] == request_no

    approver = service.identity.employee_binding("10001").approver_actor_id
    todos = service.execute("oa.workflow.todo", {}, approver)
    assert todos["status"] == "SUCCEEDED"
    assert len(todos["output"]["items"]) == 1


def test_matter_draft_submit_confirm(service: CanonicalService) -> None:
    task = service.execute(
        "oa.matter.draft",
        {"text": "写个请示，申请采购两台服务器，报信息中心"},
        "10001",
    )
    assert task["status"] == "SUCCEEDED"
    assert task["output"]["formType"] == "MATTER"
    assert task["output"]["fields"]["doc_type"] == "REQUEST"
    assert task["output"]["submittable"] is True
    draft_no = task["output"]["draftNo"]

    pending = service.execute(
        "oa.request.submit", {"draftNo": draft_no}, "10001", "matter-submit-1"
    )
    assert pending["status"] == "WAITING_CONFIRM"
    confirmed = service.confirm(
        pending["taskId"],
        pending["confirmation"]["token"],
        "APPROVE",
        None,
        "10001",
    )
    assert confirmed["status"] == "SUCCEEDED"
    assert confirmed["output"]["requestNo"].startswith("GW-")


def test_expiry_handles_naive_mysql_datetime(service: CanonicalService) -> None:
    future = (datetime.now(timezone.utc) + timedelta(seconds=60)).replace(tzinfo=None)
    active = CanonicalTask(task_id="naive-future", status="WAITING_CONFIRM",
                           expires_at=future)
    service._check_expiry(active)
    assert active.status == "WAITING_CONFIRM"

    past = (datetime.now(timezone.utc) - timedelta(seconds=60)).replace(tzinfo=None)
    expired = CanonicalTask(task_id="naive-past", status="WAITING_CONFIRM",
                            expires_at=past)
    service._check_expiry(expired)
    assert expired.status == "FAILED"
    assert expired.error is not None
    assert expired.error["code"] == "CONFIRM_EXPIRED"


def test_meeting_draft_submit_confirm(service: CanonicalService) -> None:
    task = service.execute(
        "oa.meeting.draft",
        {"text": "明天上午 10 点到 11 点，3 号楼会议室，5 个人，要投影"},
        "30001",
    )
    assert task["status"] == "SUCCEEDED"
    assert task["output"]["formType"] == "MEETING"
    assert task["output"]["submittable"] is True
    draft_no = task["output"]["draftNo"]

    pending = service.execute(
        "oa.request.submit", {"draftNo": draft_no}, "30001", "meeting-canonical-1"
    )
    assert pending["status"] == "WAITING_CONFIRM"
    confirmed = service.confirm(
        pending["taskId"],
        pending["confirmation"]["token"],
        "APPROVE",
        None,
        "30001",
    )
    assert confirmed["status"] == "SUCCEEDED"
    assert confirmed["output"]["requestNo"].startswith("MT-")


def test_submit_latest_draft_without_number(service: CanonicalService) -> None:
    service.execute(
        "oa.request.draft",
        {"text": "下周一请一天事假，家里有事"},
        "10001",
    )
    pending = service.execute("oa.request.submit", {}, "10001")
    assert pending["status"] == "WAITING_CONFIRM"
    assert pending["confirmation"]["token"]


def test_submit_reject(service: CanonicalService) -> None:
    draft = service.execute(
        "oa.request.draft",
        {"text": "下周一请一天事假，家里有事"},
        "10001",
    )
    pending = service.execute(
        "oa.request.submit",
        {"draftNo": draft["output"]["draftNo"]},
        "10001",
        "client-submit-reject",
    )
    rejected = service.confirm(
        pending["taskId"],
        pending["confirmation"]["token"],
        "REJECT",
        "不提交",
        "10001",
    )
    assert rejected["status"] == "REJECTED"
    assert rejected["error"]["code"] == "CONFIRM_REJECTED"


def test_cancel_pending_confirmation(service: CanonicalService) -> None:
    draft = service.execute(
        "oa.request.draft",
        {"text": "下周一请一天事假，家里有事"},
        "10001",
    )
    pending = service.execute(
        "oa.request.submit",
        {"draftNo": draft["output"]["draftNo"]},
        "10001",
        "client-submit-cancel",
    )
    cancelled = service.cancel_task(pending["taskId"], "10001", "不请了")
    assert cancelled["status"] == "CANCELLED"


def test_notice_directory_dashboard(service: CanonicalService) -> None:
    notice = service.execute(
        "oa.notice.draft",
        {"text": "发个通知，3号楼周六停水，主送全体业主"},
        "30001",
    )
    assert notice["status"] == "SUCCEEDED"
    assert notice["output"]["formType"] == "NOTICE"
    assert notice["output"]["draftNo"]

    archive = service.execute(
        "oa.archive.draft",
        {"text": "把合同.pdf归档到2026年，内部，5年"},
        "30001",
    )
    assert archive["status"] == "SUCCEEDED"
    assert archive["output"]["formType"] == "ARCHIVE"

    directory = service.execute("oa.directory.query", {"text": "3号楼"}, "30001")
    assert directory["status"] == "SUCCEEDED"
    assert directory["output"]["items"]

    dashboard = service.execute("oa.dashboard.summary", {}, "30001")
    assert dashboard["status"] == "SUCCEEDED"
    assert dashboard["output"]["requests"]["total"] >= 1


def test_knowledge_search(service: CanonicalService) -> None:
    task = service.execute(
        "oa.knowledge.search",
        {"query": "年假余额不足怎么办", "formType": "LEAVE"},
        "10001",
    )
    assert task["status"] == "SUCCEEDED"
    assert task["output"]["items"]
    assert task["output"]["items"][0]["docId"].startswith("policy-leave")


def test_profile_and_meta(service: CanonicalService) -> None:
    bound = service.execute(
        "oa.profile.bind",
        {"display_name": "张三", "employee_no": "E1001"},
        "10001",
    )
    assert bound["status"] == "SUCCEEDED"
    assert bound["output"]["display_name"] == "张三"

    fetched = service.execute("oa.profile.get", {}, "10001")
    assert fetched["output"]["employee_no"] == "E1001"

    meta = service.execute("oa.meta.options", {}, "10001")
    assert meta["status"] == "SUCCEEDED"
    assert "ANNUAL" in meta["output"]["leaveTypes"]
