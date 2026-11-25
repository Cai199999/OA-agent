"""公文/事项评测：R0 纯模型 / R1 规则门禁。"""

from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flow_agent import __version__
from flow_agent.config import Settings
from flow_agent.domain.matter.rules import blocking_fields, validate_matter
from flow_agent.domain.matter.schema import MatterDraft
from flow_agent.eval.dataset import MatterCase, load_matter_cases
from flow_agent.eval.metrics import CaseResult, compare_fields, compute_metrics
from flow_agent.eval.report import render_bad_cases, render_report
from flow_agent.extraction.matter import MatterExtractor
from flow_agent.extraction.postprocess import postprocess_matter


def _run_case(
    extractor: MatterExtractor, case: MatterCase, mode: str = "r0"
) -> CaseResult:
    started = time.perf_counter()
    try:
        prediction = extractor.extract(case)
        if mode == "r3":
            prediction = postprocess_matter(prediction, case)
        predicted_submittable = prediction.submittable
        rule_failures: list[str] = []
        approval_chain: list[str] = []
        if mode in {"r1", "r3"}:
            draft = MatterDraft(**prediction.fields)
            report = validate_matter(draft, case.context)
            predicted_submittable = report.submittable
            rule_failures = sorted(report.failed_codes)
            approval_chain = [node.role for node in report.approval_chain]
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
            latency_ms=(time.perf_counter() - started) * 1000,
            prompt_tokens=prediction.prompt_tokens,
            completion_tokens=prediction.completion_tokens,
            raw=prediction.raw,
        )
    except Exception as exc:  # noqa: BLE001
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


def run_matter(args: argparse.Namespace, settings: Settings) -> int:
    if args.mode not in {"r0", "r1", "r3"}:
        print("公文评测支持 --mode r0 / r1 / r3")
        return 2

    dataset_dir = Path(args.dataset)
    out_dir = (
        Path(args.out)
        if args.out
        else Path(
            f"{settings.eval_output_dir}/{datetime.now():%Y%m%d-%H%M%S}-matter-{args.mode}"
        )
    )
    cases = load_matter_cases(dataset_dir, args.dataset_set or "matter-40")
    if args.limit:
        cases = cases[: args.limit]

    if args.dry_run:
        print(f"flow-eval MATTER {args.mode.upper()}（dry-run）")
        print(
            f"  dataset={dataset_dir} set={args.dataset_set or 'matter-40'} cases={len(cases)}"
        )
        print(f"  out={out_dir} mode={args.mode}")
        print(f"  model={settings.llm_model} temperature={settings.llm_temperature}")
        print("  未调用 LLM，未写结果文件。")
        return 0

    if not cases:
        print("没有可运行用例。")
        return 2
    if not settings.llm_api_key:
        print("未配置 LLM_API_KEY，无法运行评测。")
        return 2

    concurrency = max(1, min(8, args.concurrency))
    extractor = MatterExtractor(settings)
    started_at = datetime.now(timezone.utc)
    print(
        f"开始 MATTER {args.mode.upper()}：{len(cases)} 条，并发 {concurrency}，"
        f"模型 {settings.llm_model}"
    )

    results_by_id: dict[str, CaseResult] = {}
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = {
            pool.submit(_run_case, extractor, case, args.mode): case for case in cases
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
        "form": "matter",
        "dataset": str(dataset_dir),
        "set": args.dataset_set or "matter-40",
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
    print(f"  P95 延迟     {metrics['p95_latency_ms']:.1f} ms")
    print(f"  token        {metrics['total_tokens']}")
    print(f"  报告         {out_dir / 'report.md'}")
    return 0 if metrics["errors"] == 0 else 1
