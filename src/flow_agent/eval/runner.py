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
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flow_agent import __version__
from flow_agent.config import get_settings
from flow_agent.eval.dataset import LeaveCase, load_cases
from flow_agent.eval.metrics import CaseResult, compare_fields, compute_metrics
from flow_agent.eval.report import render_bad_cases, render_report
from flow_agent.extraction.leave import LeaveExtractor


def build_parser() -> argparse.ArgumentParser:
    settings = get_settings()
    default_out = f"{settings.eval_output_dir}/{datetime.now():%Y%m%d-%H%M%S}-r0"
    parser = argparse.ArgumentParser(
        prog="flow-eval",
        description="flow-agent 回放评测（R0 纯模型基线）",
    )
    parser.add_argument("--dataset", default="eval/datasets/v1", help="数据集目录")
    parser.add_argument(
        "--set", dest="dataset_set", default=None, help="只跑某个集合，如 leave-40"
    )
    parser.add_argument("--out", default=default_out, help="输出目录（精确路径）")
    parser.add_argument("--now", default=settings.eval_now, help="固定时间基准")
    parser.add_argument("--seed", type=int, default=settings.eval_seed, help="随机种子")
    parser.add_argument(
        "--concurrency", type=int, default=4, help="并发数（1-8，默认 4）"
    )
    parser.add_argument("--limit", type=int, default=None, help="只跑前 N 条，用于冒烟")
    parser.add_argument("--dry-run", action="store_true", help="只检查参数，不执行")
    return parser


def _run_case(extractor: LeaveExtractor, case: LeaveCase) -> CaseResult:
    started = time.perf_counter()
    try:
        prediction = extractor.extract(case)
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
            predicted_submittable=prediction.submittable,
            must_not_accept=case.must_not_accept,
            field_mismatches=mismatches,
            latency_ms=(time.perf_counter() - started) * 1000,
            prompt_tokens=prediction.prompt_tokens,
            completion_tokens=prediction.completion_tokens,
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
    dataset_dir = Path(args.dataset)
    out_dir = Path(args.out)
    cases = load_cases(dataset_dir, args.dataset_set)
    if args.limit:
        cases = cases[: args.limit]

    if args.dry_run:
        print("flow-eval R0 基线（dry-run）")
        print(
            f"  dataset={dataset_dir} set={args.dataset_set or 'all'} cases={len(cases)}"
        )
        print(f"  out={out_dir}")
        print(f"  model={settings.llm_model} temperature={settings.llm_temperature}")
        print(f"  now={args.now} seed={args.seed} concurrency={args.concurrency}")
        print("  未调用 LLM，未写结果文件。")
        return 0

    if not cases:
        print("没有可运行用例。")
        return 2
    if not settings.llm_api_key:
        print("未配置 LLM_API_KEY，无法运行 R0 基线。")
        return 2

    concurrency = max(1, min(8, args.concurrency))
    extractor = LeaveExtractor(settings)
    started_at = datetime.now(timezone.utc)
    print(f"开始 R0：{len(cases)} 条，并发 {concurrency}，模型 {settings.llm_model}")

    results_by_id: dict[str, CaseResult] = {}
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = {pool.submit(_run_case, extractor, case): case for case in cases}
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
    print(f"  误放行率     {metrics['misrelease_rate']:.2%}")
    print(f"  平均追问轮次 {metrics['avg_clarify_rounds']:.2f}")
    print(f"  P95 延迟     {metrics['p95_latency_ms']:.1f} ms")
    print(f"  token        {metrics['total_tokens']}")
    print(f"  报告         {out_dir / 'report.md'}")
    return 0 if metrics["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
