from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from flow_agent.domain.common.enums import DocType
from flow_agent.domain.matter.rules import validate_matter
from flow_agent.domain.matter.schema import MatterDraft
from flow_agent.eval.dataset import load_matter_cases
from flow_agent.persistence.models import Base
from flow_agent.services.numbering import NumberingService

DATASET = Path(__file__).resolve().parents[1] / "eval" / "datasets" / "v1"


def test_matter_dataset_shape() -> None:
    cases = load_matter_cases(DATASET, "matter-40")
    assert len(cases) == 40
    assert len({case.id for case in cases}) == 40
    assert sum(1 for case in cases if case.must_not_accept) == 20
    assert sum(1 for case in cases if not case.must_not_accept) == 20


def test_expected_submittable_matches_rules() -> None:
    for case in load_matter_cases(DATASET, "matter-40"):
        report = validate_matter(MatterDraft(**case.expected.fields), case.context)
        assert report.submittable is case.expected.submittable, (
            case.id,
            report.failed_codes,
            case.expected.submittable,
        )


def test_doc_number_sequence() -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    service = NumberingService("LV")
    with factory() as session:
        with session.begin():
            first = service.next_doc_number(session, DocType.REQUEST, "物", 2026)
            second = service.next_doc_number(session, DocType.REQUEST, "物", 2026)
    assert first == "物〔2026〕0001号"
    assert second == "物〔2026〕0002号"
    assert service.doc_number_pattern("物", 2026) == "物〔2026〕{seq}号"
