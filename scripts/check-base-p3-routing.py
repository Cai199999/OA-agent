#!/usr/bin/env python3
"""S8b：P3 公告/归档自然语言路由抽查（各 5 条）。"""

from __future__ import annotations

import re
import sys

import httpx

BASE = "http://127.0.0.1:8600"
CASES = [
    ("oa.notice.draft", "发个通知，3号楼停水，11月25日到26日，公告栏发布"),
    ("oa.notice.draft", "发个全体通知，台风，11月25日到27日，公告栏和业主群"),
    ("oa.notice.draft", "发个楼栋通知，3号楼停水，明天到后天，业主群"),
    ("oa.notice.draft", "发个项目通知，电梯检修，11月26日，公告栏"),
    ("oa.notice.draft", "发个通知，停水，明天，公告栏"),
    ("oa.archive.draft", "把合同.pdf归档到2026年，内部，5年"),
    ("oa.archive.draft", "归档报告.docx，2026年，内部，5年"),
    ("oa.archive.draft", "归档通知.pdf，2026年，公开，3年"),
    ("oa.archive.draft", "归档纪要.docx，2026年，内部，5年"),
    ("oa.archive.draft", "归档照片.jpg，2025年，公开，3年"),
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
        json={"title": "p3-routing-check"},
        headers=headers,
    ).json()["data"]["sessionNo"]
    response = client.post(
        f"/api/v1/chat/sessions/{session_no}/messages",
        json={"content": text, "clientMessageId": f"p3-route-{index}"},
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
        print(f"\nP3 路由命中：{passed}/{len(CASES)}")
        return 0 if passed >= 8 else 1


if __name__ == "__main__":
    sys.exit(main())
