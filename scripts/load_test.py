#!/usr/bin/env python3
"""OA E2E 压测：健康检查、Canonical 任务读取、附件下载。

用法：
  PYTHONPATH=src python3 scripts/load_test.py --concurrency 10 --duration 8
"""

from __future__ import annotations

import argparse
import json
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
DATASET = ROOT / "eval" / "datasets" / "v1"
BASE = os.getenv("OA_BASE_URL", "http://127.0.0.1:8810").rstrip("/")
TOKEN = os.getenv("OA_INTERNAL_TOKEN", "")


@dataclass
class Result:
    latencies: list[float] = field(default_factory=list)
    statuses: dict[int, int] = field(default_factory=dict)
    errors: int = 0


def _record(result: Result, status: int, elapsed: float) -> None:
    result.latencies.append(elapsed)
    result.statuses[status] = result.statuses.get(status, 0) + 1


def run_scenario(name: str, request_fn, concurrency: int, duration: float) -> Result:
    result = Result()
    deadline = time.time() + duration
    actors = request_fn.actors

    def worker(index: int) -> None:
        with httpx.Client(base_url=BASE, timeout=20.0) as client:
            turn = index
            while time.time() < deadline:
                actor = actors[turn % len(actors)]
                turn += 1
                started = time.perf_counter()
                try:
                    response = request_fn(client, actor)
                    _record(result, response.status_code, time.perf_counter() - started)
                except Exception:  # noqa: BLE001
                    result.errors += 1

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        list(pool.map(worker, range(concurrency)))
    print(f"[{name}] requests={sum(result.statuses.values()) + result.errors} status={result.statuses}")
    return result


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round((len(ordered) - 1) * p)))
    return ordered[index]


def summary(name: str, result: Result, duration: float) -> dict:
    total = len(result.latencies) + result.errors
    return {
        "scenario": name,
        "requests": total,
        "rps": round(total / duration, 2),
        "p50_ms": round(percentile(result.latencies, 0.50) * 1000, 2),
        "p95_ms": round(percentile(result.latencies, 0.95) * 1000, 2),
        "p99_ms": round(percentile(result.latencies, 0.99) * 1000, 2),
        "errors": result.errors,
        "status": {str(k): v for k, v in sorted(result.statuses.items())},
    }


class Scenario:
    def __init__(self, actors: list[str], fn) -> None:
        self.actors = actors
        self.fn = fn

    def __call__(self, client, actor):
        return self.fn(client, actor)


def _headers(actor: str) -> dict[str, str]:
    return {"X-Internal-Token": TOKEN, "X-Actor-Id": actor}


def setup() -> tuple[str, str, list[str]]:
    from flow_agent.domain.leave.schema import LeaveDraft
    from flow_agent.eval.dataset import load_cases

    case = next(
        case for case in load_cases(DATASET, "leave-40") if case.id == "leave-001"
    )
    payload = {
        "actorId": "10002",
        "formType": "LEAVE",
        "draft": LeaveDraft(**case.expected.fields).model_dump(mode="json"),
        "context": case.context.model_dump(mode="json"),
    }
    with httpx.Client(base_url=BASE, timeout=20.0) as client:
        task = client.post(
            "/agent/v1/tasks",
            headers=_headers("10002"),
            json={"taskType": "oa.profile.get", "input": {}},
        ).json()["taskId"]

        draft = client.post(
            "/api/v1/oa/drafts", headers=_headers("10002"), json=payload
        ).json()["data"]
        upload = client.post(
            "/api/v1/oa/attachments",
            headers=_headers("10002"),
            data={"draftNo": draft["draftNo"]},
            files={"file": ("压测附件.pdf", b"%PDF-1.4 load-test\n%%EOF", "application/pdf")},
        ).json()["data"]
        submitted = client.post(
            f"/api/v1/oa/drafts/{draft['draftNo']}/submit",
            headers=_headers("10002"),
            json={"clientTaskId": f"load-setup-{uuid.uuid4().hex}", "confirmed": True},
        ).json()["data"]
        approvers = [node["actor_id"] for node in submitted.get("approvalChain") or []]
    actors = ["10002", "10001", *[str(item) for item in approvers if item]]
    return task, upload["attachmentNo"], actors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--duration", type=float, default=8.0)
    args = parser.parse_args()
    if not TOKEN:
        print("缺少 OA_INTERNAL_TOKEN")
        return 2

    task_id, attachment_no, download_actors = setup()
    read_actors = [
        "10001",
        "10002",
        "10003",
        "10004",
        "10005",
        "20002",
        "20003",
        "20004",
        "30010",
        "30011",
    ]

    health = Scenario(["health"], lambda c, a: c.get("/health"))
    task_read = Scenario(
        read_actors,
        lambda c, a: c.get(f"/agent/v1/tasks/{task_id}", headers=_headers(a)),
    )
    download = Scenario(
        download_actors,
        lambda c, a: c.get(
            f"/api/v1/oa/attachments/{attachment_no}/download", headers=_headers(a)
        ),
    )

    results = []
    for name, scenario, duration in (
        ("health", health, args.duration),
        ("canonical_task_read", task_read, args.duration),
        ("attachment_download", download, min(args.duration, 5.0)),
    ):
        result = run_scenario(name, scenario, args.concurrency, duration)
        results.append(summary(name, result, duration))

    print("\n| 场景 | 请求数 | RPS | P50 | P95 | P99 | 错误 | 状态码 |")
    print("|---|---:|---:|---:|---:|---:|---:|---|")
    for item in results:
        print(
            f"| {item['scenario']} | {item['requests']} | {item['rps']} | "
            f"{item['p50_ms']}ms | {item['p95_ms']}ms | {item['p99_ms']}ms | "
            f"{item['errors']} | {item['status']} |"
        )
    out = ROOT / "eval" / "runs" / "load" / f"load-{int(time.time())}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n结果已写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
