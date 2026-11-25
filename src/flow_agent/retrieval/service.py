"""三路检索：制度 0.2 + 用户/组织上下文 0.5 + 历史单据 0.3，再做轻量 Rerank。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from flow_agent.config import get_settings
from flow_agent.persistence.db import get_session_factory
from flow_agent.persistence.models import KnowledgeCard
from flow_agent.retrieval.index import BM25Index, IndexedDoc, normalize, overlap


@dataclass(frozen=True)
class RetrievalHit:
    source: str
    doc_id: str
    title: str
    snippet: str
    score: float
    policy_score: float
    context_score: float
    history_score: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "docId": self.doc_id,
            "title": self.title,
            "snippet": self.snippet,
            "score": round(self.score, 4),
            "policyScore": round(self.policy_score, 4),
            "contextScore": round(self.context_score, 4),
            "historyScore": round(self.history_score, 4),
        }


class RetrievalService:
    def __init__(
        self,
        session_factory: sessionmaker[Session] | None = None,
        policy_path: Path | None = None,
    ) -> None:
        self.session_factory = session_factory or get_session_factory()
        root = Path(get_settings().knowledge_dir)
        self.policy_path = policy_path or root / "policies.yaml"

    def _policies(self, form_type: str | None) -> list[IndexedDoc]:
        if not self.policy_path.exists():
            return []
        data = yaml.safe_load(self.policy_path.read_text(encoding="utf-8")) or []
        docs: list[IndexedDoc] = []
        for item in data:
            if form_type and item.get("form_type") != form_type:
                continue
            text = " ".join(
                [
                    str(item.get("title", "")),
                    str(item.get("content", "")),
                    " ".join(item.get("keywords", [])),
                ]
            )
            docs.append(
                IndexedDoc(
                    doc_id=item["id"],
                    text=text,
                    metadata={
                        "title": item.get("title", ""),
                        "content": item.get("content", ""),
                        "form_type": item.get("form_type"),
                    },
                )
            )
        return docs

    def _cards(self, form_type: str | None) -> list[IndexedDoc]:
        try:
            with self.session_factory() as session:
                stmt = select(KnowledgeCard)
                if form_type:
                    stmt = stmt.where(KnowledgeCard.form_type == form_type)
                rows = (
                    session.execute(stmt.order_by(KnowledgeCard.id.desc()).limit(200))
                    .scalars()
                    .all()
                )
        except Exception:  # noqa: BLE001 - 表不存在时降级为空
            return []
        return [
            IndexedDoc(
                doc_id=row.card_id,
                text=" ".join(
                    [
                        row.title,
                        row.summary,
                        row.content,
                        " ".join(row.keywords_json or []),
                    ]
                ),
                metadata={
                    "title": row.title,
                    "content": row.content,
                    "summary": row.summary,
                    "outcome": row.outcome,
                },
            )
            for row in rows
        ]

    @staticmethod
    def _context_text(context: Any) -> str:
        if context is None:
            return ""
        if hasattr(context, "model_dump"):
            data = context.model_dump(mode="json")
        else:
            data = context
        try:
            return json.dumps(data, ensure_ascii=False, sort_keys=True)
        except Exception:  # noqa: BLE001
            return str(data)

    def search(
        self,
        query: str,
        form_type: str | None = None,
        context: Any = None,
        top_k: int = 5,
    ) -> list[RetrievalHit]:
        policies = self._policies(form_type)
        cards = self._cards(form_type)
        if not policies and not cards:
            return []
        context_text = self._context_text(context)
        policy_scores = normalize(BM25Index(policies).scores(query) if policies else {})
        card_scores = normalize(BM25Index(cards).scores(query) if cards else {})
        context_score = overlap(query, context_text)
        hits: list[RetrievalHit] = []

        for doc in policies:
            p = policy_scores.get(doc.doc_id, 0.0)
            h = 0.0
            weighted = 0.2 * p + 0.5 * context_score + 0.3 * h
            rerank = 0.7 * weighted + 0.3 * overlap(query, doc.text)
            hits.append(
                RetrievalHit(
                    source="POLICY",
                    doc_id=doc.doc_id,
                    title=str(doc.metadata.get("title", "")),
                    snippet=str(doc.metadata.get("content", ""))[:240],
                    score=rerank,
                    policy_score=p,
                    context_score=context_score,
                    history_score=h,
                )
            )
        for doc in cards:
            h = card_scores.get(doc.doc_id, 0.0)
            weighted = 0.2 * 0 + 0.5 * context_score + 0.3 * h
            rerank = 0.7 * weighted + 0.3 * overlap(query, doc.text)
            hits.append(
                RetrievalHit(
                    source="HISTORY",
                    doc_id=doc.doc_id,
                    title=str(doc.metadata.get("title", "")),
                    snippet=str(doc.metadata.get("summary", ""))[:240],
                    score=rerank,
                    policy_score=0.0,
                    context_score=context_score,
                    history_score=h,
                )
            )
        hits.sort(key=lambda item: item.score, reverse=True)
        return hits[:top_k]
