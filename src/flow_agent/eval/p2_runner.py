"""P2 域评测：会议室 / 用印 / 采购。"""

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
from flow_agent.domain.archive.rules import (
    blocking_fields as archive_blocking,
    validate_archive,
)
from flow_agent.domain.archive.schema import ArchiveContext, ArchiveDraft
from flow_agent.domain.meeting.rules import (
    blocking_fields as meeting_blocking,
    validate_meeting,
)
from flow_agent.domain.meeting.schema import MeetingContext, MeetingDraft
from flow_agent.domain.notice.rules import (
    blocking_fields as notice_blocking,
    validate_notice,
)
from flow_agent.domain.notice.schema import NoticeContext, NoticeDraft
from flow_agent.domain.purchase.rules import (
    blocking_fields as purchase_blocking,
    validate_purchase,
)
from flow_agent.domain.purchase.schema import PurchaseContext, PurchaseDraft
from flow_agent.domain.seal.rules import blocking_fields as seal_blocking, validate_seal
from flow_agent.domain.seal.schema import SealContext, SealDraft
from flow_agent.eval.dataset import GenericCase, load_generic_cases
from flow_agent.eval.metrics import CaseResult, compare_fields, compute_metrics
from flow_agent.eval.report import render_bad_cases, render_report
from flow_agent.extraction.p2 import P2Extractor, postprocess_p2
from flow_agent.extraction.p3 import P3Extractor, postprocess_p3

CONFIG = {
    "meeting": {
        "set": "meeting-20",
        "context": MeetingContext,
        "draft": MeetingDraft,
        "validate": validate_meeting,
        "blocking": meeting_blocking,
        "extractor": "P2",
        "postprocess": postprocess_p2,
    },
    "seal": {
        "set": "seal-20",
        "context": SealContext,
        "draft": SealDraft,
        "validate": validate_seal,
        "blocking": seal_blocking,
        "extractor": "P2",
        "postprocess": postprocess_p2,
    },
    "purchase": {
        "set": "purchase-20",
        "context": PurchaseContext,
        "draft": PurchaseDraft,
        "validate": validate_purchase,
        "blocking": purchase_blocking,
        "extractor": "P2",
        "postprocess": postprocess_p2,
    },
    "notice": {
        "set": "notice-15",
        "context": NoticeContext,
        "draft": NoticeDraft,
        "validate": validate_notice,
        "blocking": notice_blocking,
        "extractor": "P3",
        "postprocess": postprocess_p3,
    },
    "archive": {
        "set": "archive-15",
        "context": ArchiveContext,
        "draft": ArchiveDraft,
        "validate": validate_archive,
        "blocking": archive_blocking,
        "extractor": "P3",
        "postprocess": postprocess_p3,
    },
}


def _run_case(
    extractor,
    case: GenericCase,
    mode: str,
    draft_model,
    validator,
    postprocess,
    blocking,
) -> CaseResult:
    started = time.perf_counter()
    try:
        prediction = extractor.extract(case)
        if mode == "r3":
            prediction = postprocess(prediction, case)
        predicted_submittable = prediction.submittable
        rule_failures: list[str] = []
        approval_chain: list[str] = []
        if mode in {"r1", "r3"}:
            draft = draft_model(**prediction.fields)
            report = validator(draft, case.context)
            predicted_submittable = report.submittable
            rule_failures = sorted(report.failed_codes)
            approval_chain = [node.role for node in report.approval_chain]
            prediction = replace(
                prediction,
                missing_fields=(blocking(report, draft) if report.blocking else []),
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


def run_p2(args: argparse.Namespace, settings: Settings) -> int:
    form = args.form
    config = CONFIG[form]
    if args.mode not in {"r0", "r1", "r3"}:
        print("P2 域评测支持 --mode r0 / r1 / r3")
        return 2
    dataset_dir = Path(args.dataset)
    set_name = args.dataset_set or config["set"]
    out_dir = (
        Path(args.out)
        if args.out
        else Path(
            f"{settings.eval_output_dir}/{datetime.now():%Y%m%d-%H%M%S}-{form}-{args.mode}"
        )
    )
    cases = load_generic_cases(dataset_dir, set_name, config["context"])
    if args.limit:
        cases = cases[: args.limit]

    if args.dry_run:
        print(f"flow-eval {form.upper()} {args.mode.upper()}（dry-run）")
        print(f"  dataset={dataset_dir} set={set_name} cases={len(cases)}")
        print(f"  out={out_dir} mode={args.mode}")
        return 0
    if not cases:
        print("没有可运行用例。")
        return 2
    if not settings.llm_api_key:
        print("未配置 LLM_API_KEY，无法运行评测。")
        return 2

    concurrency = max(1, min(8, args.concurrency))
    extractor_cls = P2Extractor if config["extractor"] == "P2" else P3Extractor
    extractor = extractor_cls(form.upper(), settings)
    started_at = datetime.now(timezone.utc)
    print(f"开始 {form.upper()} {args.mode.upper()}：{len(cases)} 条")

    results_by_id: dict[str, CaseResult] = {}
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = {
            pool.submit(
                _run_case,
                extractor,
                case,
                args.mode,
                config["draft"],
                config["validate"],
                config["postprocess"],
                config["blocking"],
            ): case
            for case in cases
        }
        done = 0
        for future in as_completed(futures):
            result = future.result()
            results_by_id[result.case_id] = result
            done += 1
            print(
                f"  [{done}/{len(cases)}] {result.case_id} "
                f"submit={result.predicted_submittable} "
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
        "form": form,
        "dataset": str(dataset_dir),
        "set": set_name,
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
    print(f"  报告         {out_dir / 'report.md'}")
    return 0 if metrics["errors"] == 0 else 1
