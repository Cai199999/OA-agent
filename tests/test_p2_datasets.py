from pathlib import Path

from flow_agent.domain.meeting.rules import validate_meeting
from flow_agent.domain.meeting.schema import MeetingContext, MeetingDraft
from flow_agent.domain.purchase.rules import validate_purchase
from flow_agent.domain.purchase.schema import PurchaseContext, PurchaseDraft
from flow_agent.domain.seal.rules import validate_seal
from flow_agent.domain.seal.schema import SealContext, SealDraft
from flow_agent.eval.dataset import load_generic_cases

DATASET = Path(__file__).resolve().parents[1] / "eval" / "datasets" / "v1"

CONFIGS = [
    ("meeting-20", MeetingContext, MeetingDraft, validate_meeting),
    ("seal-20", SealContext, SealDraft, validate_seal),
    ("purchase-20", PurchaseContext, PurchaseDraft, validate_purchase),
]


def test_p2_datasets_shape_and_consistency() -> None:
    for set_name, context_cls, draft_cls, validator in CONFIGS:
        cases = load_generic_cases(DATASET, set_name, context_cls)
        assert len(cases) == 20, set_name
        assert len({case.id for case in cases}) == 20, set_name
        assert sum(1 for case in cases if case.must_not_accept) == 10, set_name
        assert sum(1 for case in cases if not case.must_not_accept) == 10, set_name
        for case in cases:
            report = validator(draft_cls(**case.expected.fields), case.context)
            assert report.submittable is case.expected.submittable, (
                set_name,
                case.id,
                report.failed_codes,
            )
