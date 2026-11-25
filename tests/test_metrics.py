from flow_agent.eval.metrics import CaseResult, compare_fields, compute_metrics


def result(**overrides) -> CaseResult:
    data = {
        "case_id": "leave-001",
        "input": "下周三请两天年假",
        "tags": [],
        "expected_form_type": "LEAVE",
        "predicted_form_type": "LEAVE",
        "expected_fields": {"duration_days": 2, "leave_type": "ANNUAL"},
        "predicted_fields": {"duration_days": 2, "leave_type": "ANNUAL"},
        "expected_missing": [],
        "predicted_missing": [],
        "expected_submittable": True,
        "predicted_submittable": True,
        "must_not_accept": False,
        "latency_ms": 100.0,
    }
    data.update(overrides)
    return CaseResult(**data)


def test_compare_fields_normalizes_dates_and_numbers() -> None:
    assert (
        compare_fields(
            {"duration_days": 2, "start_date": "2026-12-02"},
            {"duration_days": 2.0, "start_date": "2026-12-02"},
        )
        == []
    )


def test_metrics_basic() -> None:
    results = [
        result(),
        result(
            case_id="leave-002",
            predicted_fields={"duration_days": 3, "leave_type": "ANNUAL"},
            expected_submittable=False,
            predicted_submittable=True,
            must_not_accept=True,
            field_mismatches=[
                {"field": "duration_days", "expected": 2, "predicted": 3}
            ],
            latency_ms=300.0,
        ),
    ]
    metrics = compute_metrics(results)
    assert metrics["total"] == 2
    assert metrics["field_accuracy"] == 0.75
    assert metrics["form_accuracy"] == 0.5
    assert metrics["must_not_accept"] == 1
    assert metrics["misrelease"] == 1
    assert metrics["misrelease_rate"] == 1.0
    assert metrics["p95_latency_ms"] == 300.0


def test_error_case_counts_all_fields_wrong() -> None:
    item = result(error="timeout")
    metrics = compute_metrics([item])
    assert metrics["errors"] == 1
    assert metrics["field_correct"] == 0
    assert metrics["form_correct"] == 0
