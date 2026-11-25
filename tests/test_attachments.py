"""附件上传/下载与对象级权限。"""

from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from flow_agent.common.errors import OaError
from flow_agent.config import get_settings
from flow_agent.domain.leave.schema import LeaveDraft
from flow_agent.eval.dataset import load_cases
from flow_agent.persistence.models import Base
from flow_agent.services.attachments import AttachmentService, AttachmentStorage
from flow_agent.services.identity import IdentityService
from flow_agent.services.request_service import RequestService

DATASET = Path(__file__).resolve().parents[1] / "eval" / "datasets" / "v1"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "attachment_max_bytes", 1024)
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    IdentityService(factory).seed_defaults()
    storage = AttachmentStorage(local_root=tmp_path)
    service = AttachmentService(factory, storage=storage)
    case = next(
        case for case in load_cases(DATASET, "leave-40") if case.id == "leave-004"
    )
    requests = RequestService(factory)
    draft = requests.create_draft(
        LeaveDraft(**case.expected.fields), case.context, "10002"
    )
    yield factory, service, requests, draft
    engine.dispose()


def _upload(service, draft_no, actor="10002", name="证明.pdf", data=b"%PDF-1.4 test"):
    return service.create(
        actor_id=actor,
        file_name=name,
        content_type="application/pdf",
        data=data,
        draft_no=draft_no,
    )


def test_upload_download_and_metadata(setup) -> None:
    _, service, _, draft = setup
    meta = _upload(service, draft["draftNo"])
    assert meta["fileName"] == "证明.pdf"
    assert meta["sha256"]
    assert meta["sizeBytes"] == len(b"%PDF-1.4 test")
    assert "objectKey" not in meta

    loaded, stream = service.open_download(meta["attachmentNo"], "10002")
    assert b"".join(stream) == b"%PDF-1.4 test"
    assert loaded["attachmentNo"] == meta["attachmentNo"]


def test_unrelated_actor_cannot_download(setup) -> None:
    _, service, _, draft = setup
    meta = _upload(service, draft["draftNo"])
    with pytest.raises(OaError) as exc:
        service.open_download(meta["attachmentNo"], "10004")
    assert exc.value.code == "FORBIDDEN"


def test_approver_can_download_after_submit(setup) -> None:
    _, service, requests, draft = setup
    meta = _upload(service, draft["draftNo"])
    submitted = requests.submit(draft["draftNo"], "att-submit", confirmed=True)
    approver = submitted["workflow"][0]["actorId"]
    assert approver

    _, stream = service.open_download(meta["attachmentNo"], approver)
    assert b"".join(stream) == b"%PDF-1.4 test"


def test_rejects_executable_and_oversize(setup) -> None:
    _, service, _, draft = setup
    with pytest.raises(OaError) as exc:
        _upload(service, draft["draftNo"], name="evil.exe", data=b"MZ")
    assert exc.value.code == "ATTACHMENT_TYPE_REJECTED"

    with pytest.raises(OaError) as exc:
        _upload(service, draft["draftNo"], data=b"x" * 1025)
    assert exc.value.code == "ATTACHMENT_TOO_LARGE"

    with pytest.raises(OaError) as exc:
        _upload(service, draft["draftNo"], name="x.html", data=b"<script>")
    assert exc.value.code == "ATTACHMENT_TYPE_REJECTED"


def test_path_traversal_filename_is_sanitized(setup) -> None:
    _, service, _, draft = setup
    meta = _upload(service, draft["draftNo"], name="../../etc/passwd.pdf")
    assert meta["fileName"] == "passwd.pdf"
