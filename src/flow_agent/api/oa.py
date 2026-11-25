"""S3 内部 OA API。

只做业务服务编排；Canonical v1 / Agent Card / 内部令牌在 S5 接入。
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from flow_agent.api.security import require_actor, require_internal_token
from flow_agent.config import get_settings
from flow_agent.domain.registry import get_domain
from flow_agent.retrieval.service import RetrievalService
from flow_agent.services.attachments import AttachmentService
from flow_agent.services.dashboard import DashboardService
from flow_agent.services.directory import DirectoryService
from flow_agent.services.request_service import RequestService

router = APIRouter(prefix="/api/v1/oa", tags=["oa"])


class DraftBody(BaseModel):
    actorId: str
    formType: str = "LEAVE"
    draft: dict[str, Any]
    context: dict[str, Any]


class SubmitBody(BaseModel):
    clientTaskId: str
    confirmed: bool = False


class ActionBody(BaseModel):
    actorId: str
    comment: str | None = None


class CancelBody(BaseModel):
    actorId: str
    comment: str | None = None


class EditBody(BaseModel):
    actorId: str
    edits: dict[str, Any]


def get_request_service() -> RequestService:
    return RequestService()


def _ok(data: Any) -> dict[str, Any]:
    return {"code": "OK", "message": "ok", "data": data}


@router.post("/drafts")
def create_draft(body: DraftBody) -> dict[str, Any]:
    service = get_request_service()
    domain = get_domain(body.formType)
    draft = domain.draft_model.model_validate(body.draft)
    context = domain.context_model.model_validate(body.context)
    return _ok(
        service.create_draft(draft, context, body.actorId, form_type=domain.form_type)
    )


@router.get("/drafts/{draft_no}")
def get_draft(draft_no: str) -> dict[str, Any]:
    return _ok(get_request_service().get(draft_no))


@router.patch("/drafts/{draft_no}")
def edit_draft(draft_no: str, body: EditBody) -> dict[str, Any]:
    return _ok(get_request_service().edit_draft(draft_no, body.edits, body.actorId))


@router.post("/drafts/{draft_no}/submit")
def submit_draft(draft_no: str, body: SubmitBody) -> dict[str, Any]:
    return _ok(
        get_request_service().submit(
            draft_no, body.clientTaskId, confirmed=body.confirmed
        )
    )


@router.get("/requests/{request_no}")
def get_request(request_no: str) -> dict[str, Any]:
    return _ok(get_request_service().get(request_no))


@router.get("/my-requests")
def my_requests(
    actorId: str = Query(..., description="申请人 Actor"),
) -> dict[str, Any]:
    return _ok(get_request_service().list_my_requests(actorId))


@router.get("/todos")
def todos(actorId: str = Query(..., description="审批人 Actor")) -> dict[str, Any]:
    return _ok(get_request_service().list_todos(actorId))


@router.get("/directory")
def directory(q: str | None = None) -> dict[str, Any]:
    items = DirectoryService().query(q)
    return _ok({"items": items, "total": len(items)})


@router.get("/dashboard/summary")
def dashboard_summary() -> dict[str, Any]:
    return _ok(DashboardService().summary())


@router.get("/knowledge/search")
def knowledge_search(
    q: str = Query(..., min_length=1),
    formType: str | None = None,
) -> dict[str, Any]:
    hits = RetrievalService().search(q, formType)
    return _ok({"items": [hit.to_dict() for hit in hits], "total": len(hits)})


@router.post("/attachments", dependencies=[Depends(require_internal_token)])
async def upload_attachment(
    file: UploadFile = File(...),
    draftNo: str | None = Form(default=None),
    requestNo: str | None = Form(default=None),
    actor_id: str = Depends(require_actor),
) -> dict[str, Any]:
    max_bytes = get_settings().attachment_max_bytes
    data = await file.read(max_bytes + 1)
    meta = AttachmentService().create(
        actor_id=actor_id,
        file_name=file.filename or "attachment",
        content_type=file.content_type or "application/octet-stream",
        data=data,
        draft_no=draftNo,
        request_no=requestNo,
    )
    return _ok(meta)


@router.get(
    "/attachments/{attachment_no}/metadata",
    dependencies=[Depends(require_internal_token)],
)
def attachment_metadata(
    attachment_no: str,
    actor_id: str = Depends(require_actor),
) -> dict[str, Any]:
    return _ok(AttachmentService().metadata(attachment_no, actor_id))


@router.get(
    "/attachments/{attachment_no}/download",
    dependencies=[Depends(require_internal_token)],
)
def download_attachment(
    attachment_no: str,
    actor_id: str = Depends(require_actor),
) -> StreamingResponse:
    meta, stream = AttachmentService().open_download(attachment_no, actor_id)
    filename = quote(meta["fileName"])
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
        "X-Content-Type-Options": "nosniff",
        "Content-Length": str(meta["sizeBytes"]),
    }
    return StreamingResponse(
        stream,
        media_type="application/octet-stream",
        headers=headers,
    )


@router.post("/requests/{request_no}/cancel")
def cancel(request_no: str, body: CancelBody) -> dict[str, Any]:
    return _ok(get_request_service().cancel(request_no, body.actorId, body.comment))


@router.post("/requests/{request_no}/approve")
def approve(request_no: str, body: ActionBody) -> dict[str, Any]:
    return _ok(get_request_service().approve(request_no, body.actorId, body.comment))


@router.post("/requests/{request_no}/reject")
def reject(request_no: str, body: ActionBody) -> dict[str, Any]:
    return _ok(get_request_service().reject(request_no, body.actorId, body.comment))


@router.post("/requests/{request_no}/return")
def return_for_revision(request_no: str, body: ActionBody) -> dict[str, Any]:
    return _ok(
        get_request_service().return_for_revision(
            request_no, body.actorId, body.comment
        )
    )
