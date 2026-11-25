"""S3 内部 OA API。

只做业务服务编排；Canonical v1 / Agent Card / 内部令牌在 S5 接入。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel

from flow_agent.domain.registry import get_domain
from flow_agent.retrieval.service import RetrievalService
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
