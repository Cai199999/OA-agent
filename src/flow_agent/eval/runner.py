"""评测 CLI：R0 纯模型基线 + 指标/报告输出。

用法：
  flow-eval --set leave-40 --out eval/runs/2026-11-25-r0
  flow-eval --dry-run
"""

from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import fields, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flow_agent import __version__
from flow_agent.config import get_settings
from flow_agent.domain.leave.rules import validate_leave
from flow_agent.domain.leave.schema import LeaveDraft
from flow_agent.eval.clarify_sim import run_with_clarification
from flow_agent.eval.dataset import LeaveCase, load_cases
from flow_agent.eval.metrics import CaseResult, compare_fields, compute_metrics
from flow_agent.eval.report import render_bad_cases, render_report
from flow_agent.extraction.leave import LeaveExtractor
from flow_agent.extraction.postprocess import postprocess_prediction
from flow_agent.generation.clarify import blocking_fields
from flow_agent.generation.graph import LeaveGraph


def build_parser() -> argparse.ArgumentParser:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        prog="flow-eval",
        description="flow-agent 回放评测（R0 纯模型基线）",
    )
    parser.add_argument(
        "--form",
        choices=(
            "leave",
            "matter",
            "meeting",
            "seal",
            "purchase",
            "notice",
            "archive",
        ),
        default="leave",
        help="评测域：leave / matter / meeting / seal / purchase / notice / archive",
    )
    parser.add_argument("--dataset", default="eval/datasets/v1", help="数据集目录")
    parser.add_argument(
        "--set", dest="dataset_set", default=None, help="只跑某个集合，如 leave-40"
    )
    parser.add_argument(
        "--out",
        default=None,
        help="输出目录（精确路径）；默认 eval/runs/<时间>-<mode>",
    )
    parser.add_argument("--now", default=settings.eval_now, help="固定时间基准")
    parser.add_argument("--seed", type=int, default=settings.eval_seed, help="随机种子")
    parser.add_argument(
        "--concurrency", type=int, default=4, help="并发数（1-8，默认 4）"
    )
    parser.add_argument("--limit", type=int, default=None, help="只跑前 N 条，用于冒烟")
    parser.add_argument(
        "--mode",
        choices=("r0", "r1", "r2", "r3"),
        default="r0",
        help="r0=纯模型；r1=模型+规则；r2=LangGraph+追问；r3=配置/日期归一化",
    )
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="从已有 results.jsonl 重新生成指标/报告，不调用 LLM",
    )
    parser.add_argument("--dry-run", action="store_true", help="只检查参数，不执行")
    return parser


def _load_results(out_dir: Path) -> list[CaseResult]:
    allowed = {item.name for item in fields(CaseResult)}
    results: list[CaseResult] = []
    with (out_dir / "results.jsonl").open("r", encoding="utf-8") as handle:
        for line in handle:
            data = json.loads(line)
            results.append(
                CaseResult(**{key: data[key] for key in allowed if key in data})
            )
    return results


def _run_case(
    extractor: LeaveExtractor,
    case: LeaveCase,
    mode: str = "r0",
    graph: LeaveGraph | None = None,
) -> CaseResult:
    started = time.perf_counter()
    try:
        clarify_rounds: int | None = None
        prompt_tokens = 0
        completion_tokens = 0
        if mode == "r2":
            if graph is None:
                raise ValueError("r2 模式需要 LeaveGraph")
            state, clarify_rounds, prompt_tokens, completion_tokens = (
                run_with_clarification(graph, case)
            )
            prediction = state["prediction"]
            report = state["report"]
            predicted_submittable = report.submittable
            rule_failures = sorted(report.failed_codes)
            approval_chain = [node.role for node in report.approval_chain]
            computed_duration = (
                str(report.computed_duration)
                if report.computed_duration is not None
                else None
            )
        else:
            prediction = extractor.extract(case)
            if mode == "r3":
                prediction = postprocess_prediction(prediction, case)
            prompt_tokens = prediction.prompt_tokens
            completion_tokens = prediction.completion_tokens
            predicted_submittable = prediction.submittable
            rule_failures = []
            approval_chain = []
            computed_duration = None
            if mode in {"r1", "r3"}:
                draft = LeaveDraft(**prediction.fields)
                report = validate_leave(draft, case.context)
                predicted_submittable = report.submittable
                rule_failures = sorted(report.failed_codes)
                approval_chain = [node.role for node in report.approval_chain]
                computed_duration = (
                    str(report.computed_duration)
                    if report.computed_duration is not None
                    else None
                )
                if mode == "r3":
                    prediction = replace(
                        prediction,
                        missing_fields=(
                            blocking_fields(report, draft) if report.blocking else []
                        ),
                    )

        mismatches = compare_fields(case.expected.fields, prediction.fields)
        return CaseResult(
            case_id=case.id,
            input=case.input,
            tags=case.tags,
            expected_form_type=case.expected.form_type.value,
            predicted_form_type=prediction.form_type.value,
            expected_fields=case.expected.fields,
            predicted_fields=prediction.fields,
            expected_missing=case.expected.missing,
            predicted_missing=prediction.missing_fields,
            expected_submittable=case.expected.submittable,
            predicted_submittable=predicted_submittable,
            must_not_accept=case.must_not_accept,
            field_mismatches=mismatches,
            rule_failures=rule_failures,
            approval_chain=approval_chain,
            computed_duration=computed_duration,
            clarify_rounds=clarify_rounds,
            latency_ms=(time.perf_counter() - started) * 1000,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            raw=prediction.raw,
        )
    except Exception as exc:  # noqa: BLE001 - 单条失败不中断整轮
        return CaseResult(
            case_id=case.id,
            input=case.input,
            tags=case.tags,
            expected_form_type=case.expected.form_type.value,
            predicted_form_type="ERROR",
            expected_fields=case.expected.fields,
            predicted_fields={},
            expected_missing=case.expected.missing,
            predicted_missing=[],
            expected_submittable=case.expected.submittable,
            predicted_submittable=False,
            must_not_accept=case.must_not_accept,
            latency_ms=(time.perf_counter() - started) * 1000,
            error=str(exc)[:800],
        )


def _write_outputs(
    out_dir: Path,
    meta: dict[str, Any],
    results: list[CaseResult],
    metrics: dict[str, Any],
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (out_dir / "results.jsonl").open("w", encoding="utf-8") as handle:
        for item in results:
            handle.write(json.dumps(item.to_dict(), ensure_ascii=False) + "\n")
    (out_dir / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "report.md").write_text(render_report(meta, metrics), encoding="utf-8")
    (out_dir / "bad-cases.md").write_text(render_bad_cases(results), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    if args.form == "matter" and not args.report_only:
        from flow_agent.eval.matter_runner import run_matter

        return run_matter(args, settings)
    if (
        args.form
        in {
            "meeting",
            "seal",
            "purchase",
            "notice",
            "archive",
        }
        and not args.report_only
    ):
        from flow_agent.eval.p2_runner import run_p2

        return run_p2(args, settings)
    dataset_dir = Path(args.dataset)
    out_dir = (
        Path(args.out)
        if args.out
        else Path(
            f"{settings.eval_output_dir}/{datetime.now():%Y%m%d-%H%M%S}-{args.mode}"
        )
    )

    if args.report_only:
        if (
            not (out_dir / "meta.json").exists()
            or not (out_dir / "results.jsonl").exists()
        ):
            print(f"缺少已有结果：{out_dir}")
            return 2
        meta = json.loads((out_dir / "meta.json").read_text(encoding="utf-8"))
        results = _load_results(out_dir)
        metrics = compute_metrics(
            results,
            input_price=settings.llm_input_price_per_1k,
            output_price=settings.llm_output_price_per_1k,
        )
        _write_outputs(out_dir, meta, results, metrics)
        print(
            f"已重生成报告：{out_dir}；"
            f"字段 {metrics['field_accuracy']:.2%}，误放行 {metrics['misrelease_rate']:.2%}"
        )
        return 0

    cases = load_cases(dataset_dir, args.dataset_set)
    if args.limit:
        cases = cases[: args.limit]

    if args.dry_run:
        print(f"flow-eval {args.mode.upper()}（dry-run）")
        print(
            f"  dataset={dataset_dir} set={args.dataset_set or 'all'} cases={len(cases)}"
        )
        print(f"  out={out_dir} mode={args.mode}")
        print(f"  model={settings.llm_model} temperature={settings.llm_temperature}")
        print(f"  now={args.now} seed={args.seed} concurrency={args.concurrency}")
        print("  未调用 LLM，未写结果文件。")
        return 0

    if not cases:
        print("没有可运行用例。")
        return 2
    if not settings.llm_api_key:
        print("未配置 LLM_API_KEY，无法运行评测。")
        return 2

    concurrency = max(1, min(8, args.concurrency))
    extractor = LeaveExtractor(settings)
    graph = LeaveGraph(extractor) if args.mode == "r2" else None
    started_at = datetime.now(timezone.utc)
    print(
        f"开始 {args.mode.upper()}：{len(cases)} 条，并发 {concurrency}，"
        f"模型 {settings.llm_model}"
    )

    results_by_id: dict[str, CaseResult] = {}
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = {
            pool.submit(_run_case, extractor, case, args.mode, graph): case
            for case in cases
        }
        done = 0
        for future in as_completed(futures):
            result = future.result()
            results_by_id[result.case_id] = result
            done += 1
            print(
                f"  [{done}/{len(cases)}] {result.case_id} "
                f"form={result.predicted_form_type} submit={result.predicted_submittable} "
                f"{'ERROR' if result.error else ''}"
            )

    results = [results_by_id[case.id] for case in cases if case.id in results_by_id]
    metrics = compute_metrics(
        results,
        input_price=settings.llm_input_price_per_1k,
        output_price=settings.llm_output_price_per_1k,
    )
    finished_at = datetime.now(timezone.utc)
    meta = {
        "run_id": out_dir.name,
        "dataset": str(dataset_dir),
        "set": args.dataset_set or "all",
        "cases": len(results),
        "limit": args.limit,
        "mode": args.mode,
        "model": settings.llm_model,
        "temperature": settings.llm_temperature,
        "now": args.now,
        "seed": args.seed,
        "concurrency": concurrency,
        "version": __version__,
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
        "elapsed_seconds": round((finished_at - started_at).total_seconds(), 2),
    }
    _write_outputs(out_dir, meta, results, metrics)

    print("\n结果：")
    print(f"  字段准确率   {metrics['field_accuracy']:.2%}")
    print(f"  表单准确率   {metrics['form_accuracy']:.2%}")
    print(f"  可提交准确率 {metrics['submittable_accuracy']:.2%}")
    print(f"  误放行率     {metrics['misrelease_rate']:.2%}")
    print(f"  平均追问轮次 {metrics['avg_clarify_rounds']:.2f}")
    print(f"  P95 延迟     {metrics['p95_latency_ms']:.1f} ms")
    print(f"  token        {metrics['total_tokens']}")
    print(f"  报告         {out_dir / 'report.md'}")
    return 0 if metrics["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
