#!/usr/bin/env python3
"""三路检索回放：hit@3 / MRR。"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from flow_agent.retrieval.service import RetrievalService

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "eval" / "datasets" / "v1" / "retrieval-20.yaml"


def main() -> int:
    data = yaml.safe_load(DATASET.read_text(encoding="utf-8"))
    service = RetrievalService()
    hits = 0
    rr = 0.0
    rows = []
    for case in data["cases"]:
        results = service.search(case["query"], case.get("form_type"), top_k=3)
        ids = [item.doc_id for item in results]
        expected = case["expected"]
        rank = next(
            (index + 1 for index, doc_id in enumerate(ids) if doc_id in expected),
            None,
        )
        ok = rank is not None
        hits += int(ok)
        rr += 1.0 / rank if rank else 0.0
        rows.append(
            {
                "id": case["id"],
                "query": case["query"],
                "expected": expected,
                "top3": ids,
                "rank": rank,
            }
        )
        print(f"{'PASS' if ok else 'MISS'}  {case['id']} -> {ids}")
    total = len(rows)
    summary = {
        "total": total,
        "hit_at_3": round(hits / total, 4),
        "mrr": round(rr / total, 4),
        "rows": rows,
    }
    out = ROOT / "eval" / "runs" / "retrieval-2026-11-25.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nhit@3={summary['hit_at_3']:.2%} MRR={summary['mrr']:.4f}")
    print("report", out)
    return 0 if summary["hit_at_3"] >= 0.9 else 1


if __name__ == "__main__":
    raise SystemExit(main())
