"""Canonical v1 任务端点，供底座 DynamicHttpAgentAdapter 调用。"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from flow_agent.api.security import require_actor, require_internal_token
from flow_agent.config import get_settings
from flow_agent.services.canonical_service import CanonicalService
from flow_agent.services.canonical_store import SqlCanonicalTaskStore

router = APIRouter(prefix="/agent/v1", tags=["canonical"])


class TaskRequest(BaseModel):
    taskType: str
    skillId: str | None = None
    input: dict[str, Any] = Field(default_factory=dict)
    clientTaskId: str | None = None
    executionMode: str | None = None
    correlationId: str | None = None


class ConfirmRequest(BaseModel):
    confirmationToken: str
    decision: str
    comment: str | None = None


class CancelRequest(BaseModel):
    reason: str | None = None


@lru_cache(maxsize=1)
def get_canonical_service() -> CanonicalService:
    # 测试环境继续用内存 store；运行态落库，重启后仍可查询/确认。
    if get_settings().app_env == "test":
        return CanonicalService()
    return CanonicalService(store=SqlCanonicalTaskStore())


@router.post("/tasks", dependencies=[Depends(require_internal_token)])
def submit_task(
    body: TaskRequest,
    actor_id: str = Depends(require_actor),
    trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
    service: CanonicalService = Depends(get_canonical_service),
) -> dict[str, Any]:
    return service.execute(
        body.taskType,
        body.input,
        actor_id,
        body.clientTaskId,
        trace_id,
        body.skillId,
    )


@router.get("/tasks/{task_id}", dependencies=[Depends(require_internal_token)])
def get_task(
    task_id: str,
    _: str = Depends(require_actor),
    service: CanonicalService = Depends(get_canonical_service),
) -> dict[str, Any]:
    return service.get_task(task_id)


@router.get("/tasks/{task_id}/events", dependencies=[Depends(require_internal_token)])
def get_events(
    task_id: str,
    afterSeq: int = 0,
    _: str = Depends(require_actor),
    service: CanonicalService = Depends(get_canonical_service),
) -> dict[str, Any]:
    return service.events(task_id, afterSeq)


@router.post("/tasks/{task_id}/confirm", dependencies=[Depends(require_internal_token)])
def confirm_task(
    task_id: str,
    body: ConfirmRequest,
    actor_id: str = Depends(require_actor),
    service: CanonicalService = Depends(get_canonical_service),
) -> dict[str, Any]:
    return service.confirm(
        task_id, body.confirmationToken, body.decision, body.comment, actor_id
    )


@router.post("/tasks/{task_id}/cancel", dependencies=[Depends(require_internal_token)])
def cancel_task(
    task_id: str,
    body: CancelRequest | None = None,
    actor_id: str = Depends(require_actor),
    service: CanonicalService = Depends(get_canonical_service),
) -> dict[str, Any]:
    return service.cancel_task(
        task_id, actor_id, body.reason if body is not None else None
    )
