from datetime import date, datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from flow_agent.domain.archive.rules import validate_archive
from flow_agent.domain.archive.schema import ArchiveContext, ArchiveDraft
from flow_agent.domain.common.enums import (
    ArchiveDocType,
    NoticeScope,
    SecurityLevel,
)
from flow_agent.domain.leave.schema import EmployeeBinding
from flow_agent.domain.notice.rules import validate_notice
from flow_agent.domain.notice.schema import NoticeContext, NoticeDraft
from flow_agent.eval.dataset import load_generic_cases
from flow_agent.persistence.models import Base
from flow_agent.services.dashboard import DashboardService
from flow_agent.services.directory import DirectoryService
from flow_agent.services.request_service import RequestService

BINDING = EmployeeBinding(
    employee_no="E3001",
    dept_id="物业综合部",
    position_id="综合主管",
    project_id="P-3",
    approver_actor_id="30010",
    dept_head_actor_id="30011",
    hr_actor_id="30012",
    hr_head_actor_id="30013",
    leader_actor_id="30014",
    clearance=SecurityLevel.INTERNAL,
)
NOW = datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc)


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


def notice_context(**overrides) -> NoticeContext:
    data = {"now": NOW, "binding": BINDING}
    data.update(overrides)
    return NoticeContext(**data)


def notice_draft(**overrides) -> NoticeDraft:
    data = {
        "title": "3号楼停水通知",
        "scope": NoticeScope.PROJECT,
        "project_id": "P-3",
        "valid_from": date(2026, 11, 25),
        "valid_to": date(2026, 11, 26),
        "channels": ["公告栏"],
        "content_summary": "周六上午停水请提前储水",
    }
    data.update(overrides)
    return NoticeDraft(**data)


def archive_context(**overrides) -> ArchiveContext:
    data = {"now": NOW, "binding": BINDING}
    data.update(overrides)
    return ArchiveContext(**data)


def archive_draft(**overrides) -> ArchiveDraft:
    data = {
        "file_name": "合同.pdf",
        "doc_type": ArchiveDocType.CONTRACT,
        "year": 2026,
        "security_level": SecurityLevel.INTERNAL,
        "retention_years": 5,
        "project_id": "P-3",
        "keywords": ["合同"],
    }
    data.update(overrides)
    return ArchiveDraft(**data)


def test_notice_rules() -> None:
    assert validate_notice(notice_draft(), notice_context()).submittable is True
    assert (
        "R-NT-02"
        in validate_notice(
            notice_draft(scope=NoticeScope.BUILDING, building=None),
            notice_context(),
        ).failed_codes
    )
    assert (
        "R-NT-03"
        in validate_notice(
            notice_draft(valid_to=date(2026, 11, 24)),
            notice_context(),
        ).failed_codes
    )
    assert (
        "R-NT-04"
        in validate_notice(
            notice_draft(channels=["电梯屏"]), notice_context()
        ).failed_codes
    )
    assert (
        "R-NT-05"
        in validate_notice(
            notice_draft(content_summary="停水"), notice_context()
        ).failed_codes
    )


def test_archive_rules() -> None:
    assert validate_archive(archive_draft(), archive_context()).submittable is True
    assert (
        "R-AR-01"
        in validate_archive(
            archive_draft(file_name="程序.exe"), archive_context()
        ).failed_codes
    )
    assert (
        "R-AR-02"
        in validate_archive(archive_draft(year=1999), archive_context()).failed_codes
    )
    assert (
        "R-AR-03"
        in validate_archive(
            archive_draft(security_level=SecurityLevel.PUBLIC, retention_years=1),
            archive_context(),
        ).failed_codes
    )
    assert (
        "R-AR-04"
        in validate_archive(
            archive_draft(project_id=None),
            archive_context(binding=BINDING.model_copy(update={"project_id": None})),
        ).failed_codes
    )
    assert (
        "R-AR-05"
        in validate_archive(archive_draft(keywords=[]), archive_context()).failed_codes
    )


def test_p3_datasets_consistency() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "eval" / "datasets" / "v1"
    notice_cases = load_generic_cases(root, "notice-15", NoticeContext)
    archive_cases = load_generic_cases(root, "archive-15", ArchiveContext)
    assert len(notice_cases) == 15
    assert len(archive_cases) == 15
    for case in notice_cases:
        report = validate_notice(NoticeDraft(**case.expected.fields), case.context)
        assert report.submittable is case.expected.submittable, case.id
    for case in archive_cases:
        report = validate_archive(ArchiveDraft(**case.expected.fields), case.context)
        assert report.submittable is case.expected.submittable, case.id


def test_notice_archive_service_and_dashboard(factory) -> None:
    service = RequestService(factory)
    notice = service.create_draft(
        notice_draft(), notice_context(), "30001", form_type="NOTICE"
    )
    submitted = service.submit(notice["draftNo"], "notice-1", confirmed=True)
    assert submitted["requestNo"].startswith("TZ-")
    assert (
        service.approve(submitted["requestNo"], "30010", "同意")["status"]
        == "PENDING_APPROVAL"
    )
    assert (
        service.approve(submitted["requestNo"], "30011", "同意")["status"] == "APPROVED"
    )

    archive = service.create_draft(
        archive_draft(), archive_context(), "30001", form_type="ARCHIVE"
    )
    submitted_archive = service.submit(archive["draftNo"], "archive-1", confirmed=True)
    assert submitted_archive["requestNo"].startswith("GD-")
    assert (
        service.approve(submitted_archive["requestNo"], "30010", "同意")["status"]
        == "APPROVED"
    )

    summary = DashboardService(factory).summary()
    assert summary["requests"]["total"] == 2
    assert summary["requests"]["byFormType"]["NOTICE"] == 1
    assert summary["requests"]["byFormType"]["ARCHIVE"] == 1
    assert summary["approvals"]["approved"] == 2


def test_directory_query() -> None:
    service = DirectoryService()
    items = service.query("3号楼")
    assert any(item["position"] == "项目经理" for item in items)
    assert service.project_manager("P-3")["name"] == "张经理"
