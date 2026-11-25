"""内部调用鉴权：内部令牌 + Actor 头 + 可选签名身份断言。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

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
    x_identity_assertion: str = Header(default="", alias="X-Identity-Assertion"),
) -> str:
    if not x_actor_id or not x_actor_id.strip():
        raise OaError("AUTH_ACTOR_REQUIRED", "缺少 X-Actor-Id", 401)
    actor_id = x_actor_id.strip()
    verify_identity_assertion(x_identity_assertion, actor_id)
    return actor_id


def verify_identity_assertion(assertion: str, actor_id: str) -> dict | None:
    """校验底座 HMAC 断言；密钥为空时保持兼容，required=true 时强制。"""

    settings = get_settings()
    secret = settings.base_identity_secret
    if not secret:
        if settings.identity_assertion_required:
            raise OaError(
                "AUTH_ASSERTION_NOT_CONFIGURED",
                "服务端未配置身份断言密钥",
                503,
            )
        return None
    if not assertion:
        if settings.identity_assertion_required:
            raise OaError("AUTH_ASSERTION_REQUIRED", "缺少签名身份断言", 401)
        return None
    try:
        body, signature = assertion.split(".", 1)
        expected = hmac.new(
            secret.encode("utf-8"),
            body.encode("ascii"),
            hashlib.sha256,
        ).digest()
        actual = _b64decode(signature)
        if not hmac.compare_digest(expected, actual):
            raise ValueError("signature")
        payload = json.loads(_b64decode(body))
    except (ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise OaError("AUTH_ASSERTION_INVALID", "身份断言格式或签名无效", 401) from exc

    if str(payload.get("actorId") or "") != actor_id:
        raise OaError("AUTH_ASSERTION_MISMATCH", "身份断言与 Actor 不一致", 401)
    if payload.get("aud") != settings.identity_assertion_audience:
        raise OaError("AUTH_ASSERTION_AUDIENCE", "身份断言受众不匹配", 401)
    expires = payload.get("exp")
    if not isinstance(expires, (int, float)) or expires < time.time():
        raise OaError("AUTH_ASSERTION_EXPIRED", "身份断言已过期", 401)
    return payload


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)
