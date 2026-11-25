"""附件：元数据落 MySQL，文件本体落 MinIO（测试可用本地目录）。

安全边界：
- 扩展名白名单，拒绝可执行/脚本/HTML/SVG；
- 单文件大小上限；
- 下载必须校验 actor（申请人/审批人/管理员），防止 IDOR；
- 下载响应强制 attachment + nosniff，浏览器不内联执行。
"""

from __future__ import annotations

import hashlib
import io
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from flow_agent.common.errors import OaError
from flow_agent.config import get_settings
from flow_agent.persistence.db import get_session_factory
from flow_agent.persistence.models import Attachment, Request
from flow_agent.services.identity import IdentityService

_ALLOWED_EXTENSIONS = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".ppt",
    ".pptx",
    ".txt",
    ".csv",
    ".zip",
}

_SAFE_NAME = re.compile(r"[^0-9A-Za-z一-鿿._-]+")


def safe_file_name(name: str) -> str:
    base = Path(name or "").name.replace("\\", "/").split("/")[-1]
    base = _SAFE_NAME.sub("_", base).strip("._") or "attachment"
    return base[:180]


def _extension(name: str) -> str:
    return Path(name).suffix.lower()


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


class AttachmentStorage:
    def __init__(self, local_root: Path | None = None) -> None:
        self.settings = get_settings()
        self._client = None
        if self.settings.minio_enabled:
            from minio import Minio

            self._client = Minio(
                self.settings.minio_endpoint,
                access_key=self.settings.minio_access_key,
                secret_key=self.settings.minio_secret_key,
                secure=False,
            )
            bucket = self.settings.minio_bucket
            if not self._client.bucket_exists(bucket):
                self._client.make_bucket(bucket)
        else:
            self.local_root = local_root or Path("data/attachments")
            self.local_root.mkdir(parents=True, exist_ok=True)

    def put(self, object_key: str, data: bytes, content_type: str) -> None:
        try:
            if self._client is not None:
                self._client.put_object(
                    self.settings.minio_bucket,
                    object_key,
                    io.BytesIO(data),
                    length=len(data),
                    content_type=content_type,
                )
            else:
                path = self.local_root / object_key
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        except Exception as exc:  # noqa: BLE001
            raise OaError("ATTACHMENT_STORAGE_ERROR", "附件存储不可用", 503) from exc

    def stream(self, object_key: str, chunk_size: int = 64 * 1024) -> Iterator[bytes]:
        if self._client is not None:
            response = self._client.get_object(self.settings.minio_bucket, object_key)
            try:
                while True:
                    chunk = response.read(chunk_size)
                    if not chunk:
                        break
                    yield chunk
            finally:
                response.close()
                response.release_conn()
        else:
            path = self.local_root / object_key
            if not path.exists():
                raise OaError("ATTACHMENT_NOT_FOUND", "附件文件不存在", 404)
            with path.open("rb") as handle:
                while chunk := handle.read(chunk_size):
                    yield chunk


class AttachmentService:
    def __init__(
        self,
        session_factory: sessionmaker[Session] | None = None,
        storage: AttachmentStorage | None = None,
        identity: IdentityService | None = None,
    ) -> None:
        self.session_factory = session_factory or get_session_factory()
        self.storage = storage or AttachmentStorage()
        self.identity = identity or IdentityService(self.session_factory)

    def create(
        self,
        *,
        actor_id: str,
        file_name: str,
        content_type: str,
        data: bytes,
        draft_no: str | None = None,
        request_no: str | None = None,
    ) -> dict:
        actor_id = (actor_id or "").strip()
        if not actor_id:
            raise OaError("AUTH_ACTOR_REQUIRED", "缺少 X-Actor-Id", 401)
        if not data:
            raise OaError("ATTACHMENT_EMPTY", "附件为空", 400)
        if len(data) > get_settings().attachment_max_bytes:
            raise OaError("ATTACHMENT_TOO_LARGE", "附件超过大小限制", 413)
        safe_name = safe_file_name(file_name)
        ext = _extension(safe_name)
        if ext not in _ALLOWED_EXTENSIONS:
            raise OaError(
                "ATTACHMENT_TYPE_REJECTED",
                f"不允许的附件类型：{ext or '无扩展名'}",
                400,
            )

        request_id = None
        with self.session_factory() as session:
            if request_no:
                request = session.execute(
                    select(Request).where(Request.request_no == request_no)
                ).scalar_one_or_none()
                if request is None:
                    raise OaError("NOT_FOUND", f"单据不存在：{request_no}", 404)
                self._require_upload_access(request, actor_id)
                request_id = request.id
                draft_no = request.draft_no
            elif draft_no:
                request = session.execute(
                    select(Request).where(Request.draft_no == draft_no)
                ).scalar_one_or_none()
                if request is None:
                    raise OaError("NOT_FOUND", f"草稿不存在：{draft_no}", 404)
                if request.applicant_actor_id != actor_id and not self._is_admin(
                    actor_id
                ):
                    raise OaError("FORBIDDEN", "只能给自己发起的单据上传附件", 403)
                request_id = request.id

            attachment_no = f"ATT-{uuid.uuid4().hex[:16]}"
            now = datetime.now(timezone.utc)
            object_key = f"attachments/{now:%Y/%m}/{attachment_no}/{safe_name}"
            self.storage.put(
                object_key, data, content_type or "application/octet-stream"
            )
            row = Attachment(
                attachment_no=attachment_no,
                draft_no=draft_no,
                request_no=request_no,
                request_id=request_id,
                uploader_actor_id=actor_id,
                file_name=safe_name,
                content_type=content_type or "application/octet-stream",
                size_bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                object_key=object_key,
                created_at=now.replace(tzinfo=None),
            )
            session.add(row)
            session.commit()
            return self._metadata(row)

    def metadata(self, attachment_no: str, actor_id: str) -> dict:
        with self.session_factory() as session:
            row = self._get(session, attachment_no)
            self._require_download_access(session, row, actor_id)
            return self._metadata(row)

    def open_download(
        self, attachment_no: str, actor_id: str
    ) -> tuple[dict, Iterator[bytes]]:
        with self.session_factory() as session:
            row = self._get(session, attachment_no)
            self._require_download_access(session, row, actor_id)
            meta = self._metadata(row)
            object_key = row.object_key
        return meta, self.storage.stream(object_key)

    # ---------- 权限 ----------

    def _get(self, session: Session, attachment_no: str) -> Attachment:
        row = session.execute(
            select(Attachment).where(Attachment.attachment_no == attachment_no)
        ).scalar_one_or_none()
        if row is None:
            raise OaError("NOT_FOUND", f"附件不存在：{attachment_no}", 404)
        return row

    def _require_upload_access(self, request: Request, actor_id: str) -> None:
        if request.applicant_actor_id != actor_id and not self._is_admin(actor_id):
            raise OaError("FORBIDDEN", "只能给本人单据上传附件", 403)
        if request.status not in {"DRAFT", "RETURNED"}:
            raise OaError("INVALID_STATUS", "当前状态不允许上传附件", 409)

    def _require_download_access(
        self, session: Session, row: Attachment, actor_id: str
    ) -> None:
        actor_id = (actor_id or "").strip()
        if not actor_id:
            raise OaError("AUTH_ACTOR_REQUIRED", "缺少 X-Actor-Id", 401)
        if row.uploader_actor_id == actor_id or self._is_admin(actor_id):
            return
        if row.request_id is None:
            raise OaError("FORBIDDEN", "无权下载该附件", 403)
        request = session.execute(
            select(Request)
            .options(selectinload(Request.workflow_nodes))
            .where(Request.id == row.request_id)
        ).scalar_one_or_none()
        if request is None:
            raise OaError("FORBIDDEN", "无权下载该附件", 403)
        if request.applicant_actor_id == actor_id:
            return
        if any(node.actor_id == actor_id for node in request.workflow_nodes):
            return
        raise OaError("FORBIDDEN", "无权下载该附件", 403)

    def _is_admin(self, actor_id: str) -> bool:
        roles = set(self.identity.business_roles(actor_id))
        return bool(roles & {"ADMIN", "OA_ADMIN"})

    def _metadata(self, row: Attachment) -> dict:
        return {
            "attachmentNo": row.attachment_no,
            "fileName": row.file_name,
            "contentType": row.content_type,
            "sizeBytes": row.size_bytes,
            "sha256": row.sha256,
            "draftNo": row.draft_no,
            "requestNo": row.request_no,
            "uploaderActorId": row.uploader_actor_id,
            "createdAt": _iso(row.created_at),
            "downloadUrl": f"/api/v1/oa/attachments/{row.attachment_no}/download",
        }
