"""轻量 BM25 索引（字符二元组 + 英文/数字词）。

P2 先保证可解释、可测试；后续可替换为 Milvus 向量检索。
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any


def tokenize(text: str) -> list[str]:
    text = (text or "").lower()
    tokens = re.findall(r"[a-z0-9]+", text)
    chinese = re.findall(r"[一-鿿]", text)
    tokens.extend(chinese)
    tokens.extend(
        chinese[index] + chinese[index + 1] for index in range(len(chinese) - 1)
    )
    return tokens


@dataclass(frozen=True)
class IndexedDoc:
    doc_id: str
    text: str
    metadata: dict[str, Any]


class BM25Index:
    def __init__(self, docs: list[IndexedDoc]) -> None:
        self.docs = docs
        self.term_freqs: list[Counter[str]] = []
        self.doc_lengths: list[int] = []
        self.df: Counter[str] = Counter()
        for doc in docs:
            tokens = tokenize(doc.text)
            tf = Counter(tokens)
            self.term_freqs.append(tf)
            self.doc_lengths.append(len(tokens))
            self.df.update(tf.keys())
        self.avgdl = (
            sum(self.doc_lengths) / len(self.doc_lengths) if self.doc_lengths else 1.0
        )
        self.total = len(docs)

    def scores(self, query: str, k1: float = 1.5, b: float = 0.75) -> dict[str, float]:
        query_tokens = tokenize(query)
        result: dict[str, float] = {}
        for index, doc in enumerate(self.docs):
            tf = self.term_freqs[index]
            score = 0.0
            for token in query_tokens:
                if token not in tf:
                    continue
                df = self.df[token]
                idf = math.log(1 + (self.total - df + 0.5) / (df + 0.5))
                denom = tf[token] + k1 * (
                    1 - b + b * self.doc_lengths[index] / self.avgdl
                )
                score += idf * tf[token] * (k1 + 1) / denom
            result[doc.doc_id] = score
        return result


def normalize(scores: dict[str, float]) -> dict[str, float]:
    if not scores:
        return {}
    maximum = max(scores.values()) or 1.0
    return {key: value / maximum for key, value in scores.items()}


def overlap(query: str, text: str) -> float:
    query_tokens = set(tokenize(query))
    if not query_tokens:
        return 0.0
    return len(query_tokens & set(tokenize(text))) / len(query_tokens)
