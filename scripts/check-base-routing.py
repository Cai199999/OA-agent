#!/usr/bin/env python3
"""S5 自然语言路由抽查：请假 10 条 + 公文 10 条。"""

from __future__ import annotations

import re
import sys

import httpx

BASE = "http://127.0.0.1:8600"
LEAVE = [
    "下周一请一天年假",
    "明天下午请半天调休",
    "下周三请两天病假，发烧",
    "本周五请一天事假，家里有事",
    "下个月 1 号请一天年假",
    "上周五请一天年假，补请",
    "下周三请四天年假，交接给李四",
    "下周一请三天丧假",
    "下个月第一个周一请一天年假",
    "明天请一天婚假",
]
MATTER = [
    "写个请示，申请采购服务器，报信息中心",
    "发个通知，主送全体业主，停水",
    "写个报告，关于电梯故障，报项目三部",
    "给业委会发个函，关于维修资金",
    "整理会议纪要，主送项目三部，关于周例会",
    "写个意见，主送公司领导，关于停车管理",
    "写个请示，申请采购保洁用品，报项目三部",
    "写个报告，主送公司领导，关于季度经营",
    "给供应商甲公司发函，催交付",
    "写个通知，主送 3 号楼全体业主，停水",
]


def login(client: httpx.Client) -> str:
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "admin123"},
    )
    return response.json()["data"]["accessToken"]


def session(client: httpx.Client, token: str) -> str:
    response = client.post(
        "/api/v1/chat/sessions",
        json={"title": "routing-check"},
        headers={"Authorization": f"Bearer {token}"},
    )
    return response.json()["data"]["sessionNo"]


def route(client: httpx.Client, token: str, text: str, index: int) -> str | None:
    session_no = session(client, token)
    response = client.post(
        f"/api/v1/chat/sessions/{session_no}/messages",
        json={"content": text, "clientMessageId": f"route-{index}"},
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "text/event-stream",
            "Content-Type": "application/json",
        },
        timeout=90,
    )
    match = re.search(r'"capabilityId":"([^"]+)"', response.text)
    return match.group(1) if match else None


def main() -> int:
    with httpx.Client(base_url=BASE, timeout=90) as client:
        token = login(client)
        results = []
        for index, text in enumerate(LEAVE + MATTER, start=1):
            capability = route(client, token, text, index)
            expected = "oa.request.draft" if index <= len(LEAVE) else "oa.matter.draft"
            good = capability == expected
            results.append(good)
            print(f"{'PASS' if good else 'MISS'}  {index:02d} {text} -> {capability}")
        passed = sum(results)
        print(f"\n路由命中：{passed}/{len(results)}")
        return 0 if passed >= 18 else 1


if __name__ == "__main__":
    sys.exit(main())
