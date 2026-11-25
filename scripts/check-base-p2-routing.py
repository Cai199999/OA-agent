#!/usr/bin/env python3
"""S6c：P2 三域自然语言路由抽查（会议室/用印/采购各 5 条）。"""

from __future__ import annotations

import re
import sys

import httpx

BASE = "http://127.0.0.1:8600"
CASES = [
    ("oa.meeting.draft", "明天上午 10 点到 11 点，3 号楼会议室，5 个人，要投影"),
    ("oa.meeting.draft", "下周一上午 9 点到 10 点，区域会议室，15 人，要视频"),
    ("oa.meeting.draft", "后天下午 2 点到 3 点，3 号楼会议室，8 人，要白板"),
    ("oa.meeting.draft", "下周二下午 3 点到 4 点，区域会议室，18 人，要视频"),
    ("oa.meeting.draft", "本周五上午 11 点到 12 点，3 号楼会议室，6 人"),
    ("oa.seal.draft", "把这份合同盖章，公章，两份，对外签署"),
    ("oa.seal.draft", "合同章，采购合同，三份，签署，合同编号 HT-002"),
    ("oa.seal.draft", "公章，证明，一份，出具，外带，去向业主家"),
    ("oa.seal.draft", "公章，通知，一份，张贴"),
    ("oa.seal.draft", "公章，授权书，一份，授权"),
    ("oa.purchase.draft", "采购服务器，预算 4000，供应商甲公司，IT 预算"),
    (
        "oa.purchase.draft",
        "维修电梯主板，预算 8000，供应商乙公司，MAINT 预算，两家比价",
    ),
    ("oa.purchase.draft", "采购保洁用品，预算 1000，供应商甲公司，MAINT 预算"),
    ("oa.purchase.draft", "维修水泵，预算 4500，供应商乙公司，MAINT 预算"),
    ("oa.purchase.draft", "采购电脑，预算 5000，供应商甲公司，IT 预算，两家比价"),
]


def login(client: httpx.Client) -> str:
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "admin123"},
    )
    return response.json()["data"]["accessToken"]


def route(client: httpx.Client, token: str, text: str, index: int) -> str | None:
    headers = {"Authorization": f"Bearer {token}"}
    session_no = client.post(
        "/api/v1/chat/sessions",
        json={"title": "p2-routing-check"},
        headers=headers,
    ).json()["data"]["sessionNo"]
    response = client.post(
        f"/api/v1/chat/sessions/{session_no}/messages",
        json={"content": text, "clientMessageId": f"p2-route-{index}"},
        headers={
            **headers,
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
        passed = 0
        for index, (expected, text) in enumerate(CASES, start=1):
            capability = route(client, token, text, index)
            good = capability == expected
            passed += int(good)
            print(f"{'PASS' if good else 'MISS'}  {index:02d} {text} -> {capability}")
        print(f"\nP2 路由命中：{passed}/{len(CASES)}")
        return 0 if passed >= 13 else 1


if __name__ == "__main__":
    sys.exit(main())
