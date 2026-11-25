"""Agent Card 与 Manifest 发现端点。"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from flow_agent.api.canonical import get_canonical_service
from flow_agent.api.security import require_internal_token

router = APIRouter(tags=["agent"])


@router.get("/.well-known/agent-card.json")
def agent_card(
    service=Depends(get_canonical_service),
) -> dict:
    return service.card()


@router.get(
    "/agent/v1/manifest",
    dependencies=[Depends(require_internal_token)],
)
def manifest(
    service=Depends(get_canonical_service),
) -> dict:
    return service.manifest()
