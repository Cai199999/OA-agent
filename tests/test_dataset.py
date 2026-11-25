from pathlib import Path

from flow_agent.domain.leave.rules import validate_leave
from flow_agent.domain.leave.schema import LeaveDraft
from flow_agent.eval.dataset import load_cases

DATASET = Path(__file__).resolve().parents[1] / "eval" / "datasets" / "v1"


def test_leave_dataset_shape() -> None:
    cases = load_cases(DATASET, "leave-40")
    assert len(cases) == 40
    assert len({case.id for case in cases}) == 40
    assert sum(1 for case in cases if case.must_not_accept) == 20
    assert sum(1 for case in cases if not case.must_not_accept) == 20


def test_every_case_has_tags_and_expected() -> None:
    for case in load_cases(DATASET, "leave-40"):
        assert case.tags, case.id
        assert case.expected.form_type.value == "LEAVE", case.id
        assert case.must_not_accept is (not case.expected.submittable), case.id


def test_expected_submittable_matches_rules() -> None:
    """数据集期望必须与约束层一致，防止用例和规则脱节。"""

    for case in load_cases(DATASET, "leave-40"):
        draft = LeaveDraft(**case.expected.fields)
        report = validate_leave(draft, case.context)
        assert report.submittable is case.expected.submittable, (
            case.id,
            report.failed_codes,
            case.expected.submittable,
        )
