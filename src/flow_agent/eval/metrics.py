"""评测指标：字段准确率、表单准确率、误放行率、追问轮次、延迟、成本。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any


def jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, list):
        return [jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    return value


def normalize(value: Any) -> Any:
    """统一日期/数字/列表/字符串口径，避免格式差异误判。"""

    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.isoformat()
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float, Decimal)):
        try:
            return Decimal(str(value)).normalize()
        except Exception:  # noqa: BLE001
            return value
    if isinstance(value, list):
        return sorted(normalize(item) for item in value)
    if isinstance(value, str):
        text = re.sub(r"[，。！？；、,.;!?\"'“”‘’]", "", value)
        return text.replace(" ", "").replace("　", "").strip()
    return value


def normalize_field(key: str, value: Any) -> Any:
    """字段级归一：标题去掉常见虚词，避免“关于…的”造成误判。"""

    normalized = normalize(value)
    if key == "title" and isinstance(normalized, str):
        for token in ("关于", "有关", "申请", "示例", "的"):
            normalized = normalized.replace(token, "")
    return normalized


@dataclass
class CaseResult:
    case_id: str
    input: str
    tags: list[str]
    expected_form_type: str
    predicted_form_type: str
    expected_fields: dict[str, Any]
    predicted_fields: dict[str, Any]
    expected_missing: list[str]
    predicted_missing: list[str]
    expected_submittable: bool
    predicted_submittable: bool
    must_not_accept: bool
    latency_ms: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    error: str | None = None
    raw: str = ""
    field_mismatches: list[dict[str, Any]] = field(default_factory=list)
    rule_failures: list[str] = field(default_factory=list)
    approval_chain: list[str] = field(default_factory=list)
    computed_duration: str | None = None
    clarify_rounds: int | None = None

    @property
    def form_correct(self) -> bool:
        return (
            self.error is None
            and self.expected_form_type == self.predicted_form_type
            and not self.field_mismatches
            and set(self.expected_missing) == set(self.predicted_missing)
        )

    @property
    def misrelease(self) -> bool:
        return bool(self.must_not_accept and self.predicted_submittable)

    def to_dict(self) -> dict[str, Any]:
        return jsonable(
            {
                "case_id": self.case_id,
                "input": self.input,
                "tags": self.tags,
                "expected_form_type": self.expected_form_type,
                "predicted_form_type": self.predicted_form_type,
                "expected_fields": self.expected_fields,
                "predicted_fields": self.predicted_fields,
                "expected_missing": self.expected_missing,
                "predicted_missing": self.predicted_missing,
                "expected_submittable": self.expected_submittable,
                "predicted_submittable": self.predicted_submittable,
                "must_not_accept": self.must_not_accept,
                "field_mismatches": self.field_mismatches,
                "rule_failures": self.rule_failures,
                "approval_chain": self.approval_chain,
                "computed_duration": self.computed_duration,
                "clarify_rounds": self.clarify_rounds,
                "form_correct": self.form_correct,
                "misrelease": self.misrelease,
                "latency_ms": round(self.latency_ms, 1),
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "error": self.error,
                "raw": self.raw,
            }
        )


def compare_fields(
    expected: dict[str, Any], predicted: dict[str, Any]
) -> list[dict[str, Any]]:
    mismatches: list[dict[str, Any]] = []
    for key, expected_value in expected.items():
        predicted_value = predicted.get(key)
        if normalize_field(key, expected_value) != normalize_field(
            key, predicted_value
        ):
            mismatches.append(
                {
                    "field": key,
                    "expected": jsonable(expected_value),
                    "predicted": jsonable(predicted_value),
                }
            )
    return mismatches


def p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(len(ordered) * 0.95 + 0.999999) - 1))
    return round(ordered[index], 1)


def compute_metrics(
    results: list[CaseResult], *, input_price: float = 0.0, output_price: float = 0.0
) -> dict[str, Any]:
    total = len(results)
    errors = sum(1 for item in results if item.error)
    field_correct = sum(
        0 if item.error else len(item.expected_fields) - len(item.field_mismatches)
        for item in results
    )
    field_total = sum(len(item.expected_fields) for item in results)
    form_correct = sum(1 for item in results if item.form_correct)
    submittable_correct = sum(
        1 for item in results if item.expected_submittable == item.predicted_submittable
    )
    must_not_accept = [item for item in results if item.must_not_accept]
    misrelease = sum(1 for item in must_not_accept if item.misrelease)
    clarify_rounds = sum(
        (
            item.clarify_rounds
            if item.clarify_rounds is not None
            else (1 if item.predicted_missing else 0)
        )
        for item in results
    )
    prompt_tokens = sum(item.prompt_tokens for item in results)
    completion_tokens = sum(item.completion_tokens for item in results)
    cost = (
        prompt_tokens / 1000.0 * input_price + completion_tokens / 1000.0 * output_price
    )

    by_field: dict[str, dict[str, Any]] = {}
    for item in results:
        for key, expected_value in item.expected_fields.items():
            bucket = by_field.setdefault(key, {"correct": 0, "total": 0})
            bucket["total"] += 1
            if item.error is None and normalize_field(
                key, expected_value
            ) == normalize_field(key, item.predicted_fields.get(key)):
                bucket["correct"] += 1
    for bucket in by_field.values():
        bucket["accuracy"] = (
            round(bucket["correct"] / bucket["total"], 4) if bucket["total"] else 0.0
        )

    by_form: dict[str, dict[str, Any]] = {}
    for item in results:
        bucket = by_form.setdefault(
            item.expected_form_type,
            {
                "total": 0,
                "field_correct": 0,
                "field_total": 0,
                "form_correct": 0,
                "submittable_correct": 0,
                "must_not_accept": 0,
                "misrelease": 0,
            },
        )
        bucket["total"] += 1
        bucket["field_correct"] += (
            0 if item.error else len(item.expected_fields) - len(item.field_mismatches)
        )
        bucket["field_total"] += len(item.expected_fields)
        bucket["form_correct"] += int(item.form_correct)
        bucket["submittable_correct"] += int(
            item.expected_submittable == item.predicted_submittable
        )
        bucket["must_not_accept"] += int(item.must_not_accept)
        bucket["misrelease"] += int(item.misrelease)

    for bucket in by_form.values():
        bucket["field_accuracy"] = (
            round(bucket["field_correct"] / bucket["field_total"], 4)
            if bucket["field_total"]
            else 0.0
        )
        bucket["form_accuracy"] = (
            round(bucket["form_correct"] / bucket["total"], 4)
            if bucket["total"]
            else 0.0
        )
        bucket["submittable_accuracy"] = (
            round(bucket["submittable_correct"] / bucket["total"], 4)
            if bucket["total"]
            else 0.0
        )
        bucket["misrelease_rate"] = (
            round(bucket["misrelease"] / bucket["must_not_accept"], 4)
            if bucket["must_not_accept"]
            else 0.0
        )

    return {
        "total": total,
        "errors": errors,
        "field_correct": field_correct,
        "field_total": field_total,
        "field_accuracy": round(field_correct / field_total, 4) if field_total else 0.0,
        "form_correct": form_correct,
        "form_accuracy": round(form_correct / total, 4) if total else 0.0,
        "submittable_correct": submittable_correct,
        "submittable_accuracy": (
            round(submittable_correct / total, 4) if total else 0.0
        ),
        "must_not_accept": len(must_not_accept),
        "misrelease": misrelease,
        "misrelease_rate": (
            round(misrelease / len(must_not_accept), 4) if must_not_accept else 0.0
        ),
        "avg_clarify_rounds": round(clarify_rounds / total, 4) if total else 0.0,
        "p95_latency_ms": p95([item.latency_ms for item in results]),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
        "cost_cny": round(cost, 6),
        "by_form_type": by_form,
        "by_field": by_field,
    }
