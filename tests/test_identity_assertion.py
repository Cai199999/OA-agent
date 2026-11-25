"""底座签名身份断言：签名、过期、受众、Actor 绑定。"""

import base64
import hashlib
import hmac
import json
import time
from types import SimpleNamespace

import pytest

from flow_agent.api import security
from flow_agent.common.errors import OaError

SECRET = "test-identity-secret"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _sign(payload: dict, secret: str = SECRET) -> str:
    body = _b64(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256)
    return body + "." + _b64(signature.digest())


def _settings(**overrides):
    values = {
        "base_identity_secret": SECRET,
        "identity_assertion_required": True,
        "identity_assertion_audience": "agent-task-v1",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.fixture(autouse=True)
def _patch_settings(monkeypatch):
    monkeypatch.setattr(security, "get_settings", lambda: _settings())


def _payload(actor: str = "10002") -> dict:
    now = int(time.time())
    return {
        "actorId": actor,
        "roles": ["WORKER"],
        "tenantId": "0",
        "aud": "agent-task-v1",
        "iat": now,
        "exp": now + 120,
    }


def test_valid_assertion_returns_payload() -> None:
    payload = _payload()
    verified = security.verify_identity_assertion(_sign(payload), "10002")
    assert verified["actorId"] == "10002"
    assert verified["roles"] == ["WORKER"]


def test_tampered_actor_is_rejected() -> None:
    with pytest.raises(OaError) as exc:
        security.verify_identity_assertion(_sign(_payload("10002")), "10001")
    assert exc.value.code == "AUTH_ASSERTION_MISMATCH"


def test_bad_signature_is_rejected() -> None:
    token = _sign(_payload(), secret="other-secret")
    with pytest.raises(OaError) as exc:
        security.verify_identity_assertion(token, "10002")
    assert exc.value.code == "AUTH_ASSERTION_INVALID"


def test_expired_and_wrong_audience_are_rejected() -> None:
    expired = _payload()
    expired["exp"] = int(time.time()) - 1
    with pytest.raises(OaError) as exc:
        security.verify_identity_assertion(_sign(expired), "10002")
    assert exc.value.code == "AUTH_ASSERTION_EXPIRED"

    wrong_aud = _payload()
    wrong_aud["aud"] = "other"
    with pytest.raises(OaError) as exc:
        security.verify_identity_assertion(_sign(wrong_aud), "10002")
    assert exc.value.code == "AUTH_ASSERTION_AUDIENCE"


def test_missing_assertion_can_be_required_or_optional(monkeypatch) -> None:
    with pytest.raises(OaError) as exc:
        security.verify_identity_assertion("", "10002")
    assert exc.value.code == "AUTH_ASSERTION_REQUIRED"

    monkeypatch.setattr(
        security,
        "get_settings",
        lambda: _settings(identity_assertion_required=False),
    )
    assert security.verify_identity_assertion("", "10002") is None
