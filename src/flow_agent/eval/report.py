"""评测报告渲染。"""

from __future__ import annotations

from typing import Any

from flow_agent.eval.metrics import CaseResult


def render_report(meta: dict[str, Any], metrics: dict[str, Any]) -> str:
    lines = [
        "# flow-agent 评测报告",
        "",
        f"- 运行：`{meta.get('run_id', '')}`",
        f"- 表单域：`{meta.get('form', 'leave')}`",
        f"- 数据集：`{meta.get('dataset', '')}` / `{meta.get('set', '')}`",
        f"- 模式：`{meta.get('mode', 'r0')}`",
        f"- 模型：`{meta.get('model', '')}`，temperature={meta.get('temperature')}",
        f"- 固定时间：`{meta.get('now', '')}`，seed={meta.get('seed')}",
        f"- 用例数：{metrics['total']}，错误：{metrics['errors']}",
        "",
        "## 总览",
        "",
        "| 指标 | 值 |",
        "|---|---:|",
        f"| 字段准确率 | {metrics['field_accuracy']:.2%}（{metrics['field_correct']}/{metrics['field_total']}） |",
        f"| 表单整体准确率 | {metrics['form_accuracy']:.2%}（{metrics['form_correct']}/{metrics['total']}） |",
        f"| 可提交判定准确率 | {metrics['submittable_accuracy']:.2%}（{metrics['submittable_correct']}/{metrics['total']}） |",
        f"| 误放行率 | {metrics['misrelease_rate']:.2%}（{metrics['misrelease']}/{metrics['must_not_accept']}） |",
        f"| 平均追问轮次 | {metrics['avg_clarify_rounds']:.2f} |",
        f"| P95 延迟 | {metrics['p95_latency_ms']:.1f} ms |",
        f"| token | {metrics['total_tokens']}（prompt={metrics['prompt_tokens']} / completion={metrics['completion_tokens']}） |",
        f"| 估算成本 | ¥{metrics['cost_cny']:.6f} |",
        "",
        "## 分域",
        "",
        "| 表单 | 用例 | 字段准确率 | 表单准确率 | 可提交准确率 | 误放行 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for form_type, bucket in metrics["by_form_type"].items():
        lines.append(
            f"| {form_type} | {bucket['total']} | {bucket['field_accuracy']:.2%} | "
            f"{bucket['form_accuracy']:.2%} | {bucket['submittable_accuracy']:.2%} | "
            f"{bucket['misrelease']}/{bucket['must_not_accept']} |"
        )
    if metrics.get("by_field"):
        lines += [
            "",
            "## 分字段",
            "",
            "| 字段 | 准确率 | 样本 |",
            "|---|---:|---:|",
        ]
        for field, bucket in sorted(
            metrics["by_field"].items(),
            key=lambda item: item[1]["accuracy"],
        ):
            lines.append(
                f"| `{field}` | {bucket['accuracy']:.2%} | {bucket['total']} |"
            )

    lines += [
        "",
        "## 口径",
        "",
        "- **字段准确率**：预测正确字段数 / 期望字段总数（微平均）。",
        "- **表单整体准确率**：表单类型、全部期望字段、缺失集合都一致才算对（严格口径）。",
        "- **误放行率**：期望拒绝/追问但模型给出可提交草稿的比例，是最重要的安全指标。",
    ]
    if meta.get("mode") == "r2":
        lines.append(
            "- **追问轮次**：LangGraph 实际追问轮次，由期望字段模拟回答；最多 3 轮。"
        )
    else:
        lines.append(
            "- **追问轮次**：模型输出 `missing_fields` 非空记 1 轮；单轮评测，不代表最终交互轮次。"
        )
    if meta.get("mode") == "r2":
        lines.append(
            "- R2 在 R1 基础上加入 LangGraph 追问；追问轮次由期望字段模拟回答，"
            "仅用于评测追问策略，不代表真实用户一定能答出。"
        )
    elif meta.get("mode") == "r3":
        lines.append(
            "- R3 在 R1 基础上加入原文天数/日期归一化与补请证据纠正；"
            "不改变规则层与模型调用次数。"
        )
    elif meta.get("mode") == "r1":
        lines.append(
            "- R1 在模型抽取后接入约束层；可提交判定由规则一票否决，"
            "字段抽取错误仍可能影响最终结果。"
        )
    else:
        lines.append(
            "- R0 不使用约束层；余额、重叠、值守、在岗人数等规则失败属于预期基线缺口。"
        )
    lines.append("")
    return "\n".join(lines)


def _missing_mismatch(item: CaseResult) -> bool:
    return set(item.expected_missing) != set(item.predicted_missing)


def render_bad_cases(results: list[CaseResult], limit: int = 10) -> str:
    bad = [
        item
        for item in results
        if item.error
        or item.field_mismatches
        or item.misrelease
        or _missing_mismatch(item)
    ]
    lines = ["# 坏例墙（Top {}）".format(min(limit, len(bad))), ""]
    if not bad:
        lines.append("本轮没有坏例。")
        return "\n".join(lines)

    for item in bad[:limit]:
        lines.append(f"## {item.case_id}")
        lines.append("")
        lines.append(f"- 输入：{item.input}")
        lines.append(
            f"- 期望：submittable={item.expected_submittable}，missing={item.expected_missing}"
        )
        lines.append(
            f"- 预测：submittable={item.predicted_submittable}，missing={item.predicted_missing}"
        )
        if _missing_mismatch(item):
            lines.append(
                f"- 缺失集合：期望 {item.expected_missing}，预测 {item.predicted_missing}"
            )
        if item.clarify_rounds is not None:
            lines.append(f"- 追问轮次：{item.clarify_rounds}")
        if item.rule_failures:
            lines.append(f"- 规则失败：`{', '.join(item.rule_failures)}`")
        if item.misrelease:
            lines.append("- **误放行**：期望不可提交，模型给出可提交草稿")
        if item.error:
            lines.append(f"- 错误：`{item.error}`")
        for mismatch in item.field_mismatches:
            lines.append(
                f"- 字段 `{mismatch['field']}`：期望 `{mismatch['expected']}`，预测 `{mismatch['predicted']}`"
            )
        lines.append("")
    return "\n".join(lines)
