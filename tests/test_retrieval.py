from pathlib import Path

import yaml

from flow_agent.retrieval.service import RetrievalService

ROOT = Path(__file__).resolve().parents[1]


def test_policy_retrieval_top_hit() -> None:
    service = RetrievalService()
    hits = service.search("年假余额不足怎么办", "LEAVE", top_k=3)
    assert hits
    assert hits[0].doc_id == "policy-leave-balance"
    assert hits[0].policy_score > 0
    assert hits[0].source == "POLICY"


def test_retrieval_20_hit_at_3() -> None:
    data = yaml.safe_load(
        (ROOT / "eval" / "datasets" / "v1" / "retrieval-20.yaml").read_text(
            encoding="utf-8"
        )
    )
    service = RetrievalService()
    hits = 0
    for case in data["cases"]:
        ids = [
            hit.doc_id
            for hit in service.search(case["query"], case.get("form_type"), top_k=3)
        ]
        if set(ids) & set(case["expected"]):
            hits += 1
    assert hits / len(data["cases"]) >= 0.9
