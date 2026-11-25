"""内部调用鉴权：内部令牌 + Actor 头。"""

from __future__ import annotations

from fastapi import Header

from flow_agent.common.errors import OaError
from flow_agent.config import get_settings


def require_internal_token(
    x_internal_token: str = Header(default="", alias="X-Internal-Token"),
) -> None:
    expected = get_settings().oa_internal_token
    if expected and x_internal_token != expected:
        raise OaError("AUTH_UNAUTHORIZED", "内部令牌无效", 401)


def require_actor(
    x_actor_id: str = Header(default="", alias="X-Actor-Id"),
) -> str:
    if not x_actor_id or not x_actor_id.strip():
        raise OaError("AUTH_ACTOR_REQUIRED", "缺少 X-Actor-Id", 401)
    return x_actor_id.strip()
