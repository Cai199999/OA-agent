#!/usr/bin/env python3
"""S5 底座接入检查：安装、能力、草稿、确认提交、查询、取消、卸载。

用法：
  python3 scripts/check-base-integration.py             # 安装并跑主链路，保留安装
  python3 scripts/check-base-integration.py --verify-only
  python3 scripts/check-base-integration.py --uninstall
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
BASE = os.getenv("BASE_URL", "http://127.0.0.1:8600").rstrip("/")
CARD = os.getenv("OA_CARD_URL", "http://127.0.0.1:8810/.well-known/agent-card.json")


def _env_value(key: str) -> str:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith(f"{key}="):
            value = line.split("=", 1)[1].strip()
            if value:
                return value
    raise SystemExit(f".env 缺少 {key}")


OA_TOKEN = _env_value("OA_INTERNAL_TOKEN")
AGENT_KEY = "oa-entry-agent"


def fail(message: str) -> None:
    print(f"FAIL  {message}")
    raise SystemExit(1)


def ok(message: str) -> None:
    print(f"PASS  {message}")


def data(response: httpx.Response) -> Any:
    if response.status_code >= 300:
        fail(
            f"{response.request.method} {response.request.url} -> {response.status_code} {response.text[:500]}"
        )
    body = response.json()
    return body.get("data", body)


def login(client: httpx.Client, username: str, password: str) -> str:
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
    )
    return data(response)["accessToken"]


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def tool_names(client: httpx.Client, token: str) -> set[str]:
    return {
        item["name"] for item in data(client.get("/api/v1/tools", headers=auth(token)))
    }


def execute(
    client: httpx.Client, token: str, name: str, payload: dict[str, Any]
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/tools/{name}/execute", json=payload, headers=auth(token)
    )
    return data(response)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()

    with httpx.Client(base_url=BASE, timeout=90) as client:
        if client.get("/health").status_code != 200:
            fail("底座不可用")
        admin = login(client, "admin", "admin123")

        if args.uninstall:
            data(
                client.delete(f"/api/v1/admin/agents/{AGENT_KEY}", headers=auth(admin))
            )
            if any(name.startswith("oa.") for name in tool_names(client, admin)):
                fail("卸载后仍存在 OA 能力")
            ok("卸载后 OA 能力消失")
            return 0

        agents = data(client.get("/api/v1/agents", headers=auth(admin)))
        installed = any(item["agentKey"] == AGENT_KEY for item in agents)
        if not installed:
            if args.verify_only:
                fail("未安装 oa-entry-agent")
            installed_view = data(
                client.post(
                    "/api/v1/admin/agents/install",
                    json={"cardUrl": CARD, "internalToken": OA_TOKEN},
                    headers=auth(admin),
                )
            )
            if installed_view.get("agentKey") != AGENT_KEY:
                fail(f"安装返回异常：{installed_view}")
            ok("从 Agent Card URL 安装成功")
        else:
            ok("Agent 已安装（重启恢复或重复运行）")

        names = tool_names(client, admin)
        for capability in (
            "oa.request.draft",
            "oa.request.submit",
            "oa.request.query",
            "oa.request.cancel",
            "oa.workflow.todo",
        ):
            if capability not in names:
                fail(f"能力目录缺少 {capability}")
        ok("OA 能力出现在底座工具目录")

        if args.verify_only:
            return 0

        draft_task = execute(
            client,
            admin,
            "oa.request.draft",
            {"text": "下周一请一天事假，家里有事"},
        )
        if draft_task.get("status") != "SUCCEEDED":
            fail(f"草稿任务失败：{draft_task}")
        draft_output = draft_task.get("output") or {}
        draft_no = draft_output.get("draftNo")
        if not draft_no:
            fail(f"草稿缺少 draftNo：{draft_output}")
        ok(f"草稿成功：{draft_no}")

        submit_task = execute(client, admin, "oa.request.submit", {"draftNo": draft_no})
        if submit_task.get("status") != "WAITING_CONFIRM":
            fail(f"提交未进入确认：{submit_task}")
        if not submit_task.get("confirmation"):
            fail("缺少 confirmation")
        ok("提交进入 WAITING_CONFIRM（浏览器不暴露 token）")

        confirmed = data(
            client.post(
                f"/api/v1/tasks/{submit_task['taskNo']}/confirm",
                json={"decision": "APPROVE", "comment": "同意"},
                headers=auth(admin),
            )
        )
        if confirmed.get("status") != "SUCCEEDED":
            fail(f"确认后未成功：{confirmed}")
        request_no = (confirmed.get("output") or {}).get("requestNo")
        if not request_no:
            fail(f"确认后缺少 requestNo：{confirmed}")
        ok(f"确认提交成功：{request_no}")

        query_task = execute(
            client, admin, "oa.request.query", {"requestNo": request_no}
        )
        if query_task.get("status") != "SUCCEEDED":
            fail(f"查询失败：{query_task}")
        if (query_task.get("output") or {}).get("status") != "PENDING_APPROVAL":
            fail(f"查询状态异常：{query_task}")
        ok("查询返回 PENDING_APPROVAL")

        user = login(client, "user", "user123")
        user_tools = tool_names(client, user)
        if "oa.request.draft" not in user_tools:
            fail("BASE 用户看不到 oa.request.draft（H3 权限未生效）")
        ok("BASE 用户可见 OA 能力（H3 权限生效）")

        forms = data(client.get("/api/v1/profile/forms", headers=auth(admin)))
        sections = forms.get("sections", [])
        if not any(section.get("agentKey") == AGENT_KEY for section in sections):
            fail(f"个人中心未聚合 OA 资料段：{[s.get('agentKey') for s in sections]}")
        ok("个人中心出现 OA 资料段（H2 表单聚合）")

        draft2 = execute(
            client,
            admin,
            "oa.request.draft",
            {"text": "下周一请一天事假，家里有事"},
        )
        submit2 = execute(
            client,
            admin,
            "oa.request.submit",
            {"draftNo": draft2["output"]["draftNo"]},
        )
        cancelled = data(
            client.post(
                f"/api/v1/tasks/{submit2['taskNo']}/cancel",
                json={"reason": "联调取消"},
                headers=auth(admin),
            )
        )
        if cancelled.get("status") != "CANCELLED":
            fail(f"取消失败：{cancelled}")
        ok("取消链路成功")

        print("\nS5 主链路检查通过；Agent 保留安装，可继续做重启/故障注入。")
        return 0


if __name__ == "__main__":
    sys.exit(main())
