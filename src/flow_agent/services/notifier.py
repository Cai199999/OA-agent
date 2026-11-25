"""底座站内通知客户端。

底座负责存储/未读/实时推送，OA 只负责在业务节点调用并给出接收人。
通知失败不影响主流程：单据已经落库，通知可重试且底座按 dedupKey 去重。
"""

from __future__ import annotations

import logging

import httpx

from flow_agent.config import get_settings

logger = logging.getLogger(__name__)


class Notifier:
    def __init__(
        self,
        base_url: str | None = None,
        token: str | None = None,
        timeout: float | None = None,
        source_agent: str = "oa-entry-agent",
    ) -> None:
        settings = get_settings()
        self.base_url = (base_url or settings.base_api_base_url).rstrip("/")
        self.token = settings.base_notify_token if token is None else token
        self.timeout = timeout or settings.base_notify_timeout_seconds
        self.source_agent = source_agent
        # 测试环境不发起真实 HTTP；未配置令牌时静默关闭。
        self.enabled = settings.app_env != "test" and bool(self.token)

    def send(
        self,
        *,
        recipient_actor_id: str,
        title: str,
        content: str,
        dedup_key: str,
        link_url: str | None = None,
        category: str = "OA",
        biz_type: str | None = None,
        biz_id: str | None = None,
        trace_id: str | None = None,
    ) -> bool:
        if not self.enabled:
            return False
        payload = {
            "recipientActorId": str(recipient_actor_id),
            "sourceAgent": self.source_agent,
            "category": category,
            "title": title,
            "content": content,
            "linkUrl": link_url,
            "bizType": biz_type,
            "bizId": biz_id,
            "dedupKey": dedup_key,
        }
        headers = {"X-Internal-Token": self.token}
        if trace_id:
            headers["X-Trace-Id"] = trace_id
        try:
            response = httpx.post(
                f"{self.base_url}/api/v1/internal/notifications",
                json=payload,
                headers=headers,
                timeout=self.timeout,
            )
            if 200 <= response.status_code < 300:
                return True
            logger.warning(
                "通知写入失败 status=%s body=%s",
                response.status_code,
                response.text[:200],
            )
        except httpx.HTTPError as exc:
            logger.warning("通知写入异常：%s", exc)
        return False
