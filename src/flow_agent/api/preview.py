"""A4 单据/合同预览页面（本机演示用）。"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from flow_agent.common.errors import OaError
from flow_agent.preview.renderer import (
    render_contract_template,
    render_index,
    render_leave_template,
    render_request,
)
from flow_agent.services.request_service import RequestService

router = APIRouter(prefix="/preview", tags=["preview"])


@router.get("", response_class=HTMLResponse)
def index() -> str:
    try:
        recent = RequestService().list_recent(20)
    except Exception:  # noqa: BLE001 - 预览目录不应因 DB 异常不可用
        recent = []
    return render_index(recent)


@router.get("/templates/leave", response_class=HTMLResponse)
def leave_template() -> str:
    return render_leave_template()


@router.get("/templates/contract", response_class=HTMLResponse)
def contract_template() -> str:
    return render_contract_template()


@router.get("/drafts/{key}", response_class=HTMLResponse)
def draft_preview(key: str) -> str:
    try:
        view = RequestService().get(key)
    except OaError as exc:
        return HTMLResponse(
            status_code=exc.status_code,
            content=f"<h1>{exc.status_code}</h1><p>{exc.message}</p>",
        )
    return render_request(view)


@router.get("/requests/{key}", response_class=HTMLResponse)
def request_preview(key: str) -> str:
    return draft_preview(key)
