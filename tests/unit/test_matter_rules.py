from datetime import datetime, timezone

from flow_agent.domain.common.enums import DocType, SecurityLevel, Urgency
from flow_agent.domain.leave.schema import EmployeeBinding
from flow_agent.domain.matter.rules import blocking_fields, validate_matter
from flow_agent.domain.matter.schema import MatterContext, MatterDraft

BINDING = EmployeeBinding(
    employee_no="E2001",
    dept_id="物业综合部",
    position_id="综合主管",
    project_id="P-3",
    approver_actor_id="20010",
    dept_head_actor_id="20011",
    hr_actor_id="20012",
    hr_head_actor_id="20013",
    leader_actor_id="20014",
    clearance=SecurityLevel.INTERNAL,
)
DIRECTORY = {
    "信息中心": "30001",
    "业委会": "30002",
    "项目三部": "30004",
    "公司领导": "30005",
    "财务部": "30006",
}


def context(**overrides) -> MatterContext:
    data = {
        "now": datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc),
        "timezone": "Asia/Shanghai",
        "binding": BINDING,
        "directory": DIRECTORY,
        "source_text": "写个请示，申请采购两台服务器，报信息中心",
    }
    data.update(overrides)
    return MatterContext(**data)


def draft(**overrides) -> MatterDraft:
    data = {
        "doc_type": DocType.REQUEST,
        "title": "关于采购两台服务器的请示",
        "addressee": ["信息中心"],
        "cc": [],
        "security_level": SecurityLevel.INTERNAL,
        "urgency": Urgency.NORMAL,
        "project_id": "P-3",
    }
    data.update(overrides)
    return MatterDraft(**data)


def failed(report) -> set[str]:
    return report.failed_codes


def test_matter_happy_path() -> None:
    report = validate_matter(draft(), context())
    assert report.submittable is True
    assert report.failed_codes == set()
    assert [node.role for node in report.approval_chain] == ["直属主管", "部门负责人"]


def test_request_must_have_one_addressee() -> None:
    report = validate_matter(draft(addressee=["信息中心", "项目三部"]), context())
    assert "R-DOC-02" in failed(report)
    assert report.submittable is False


def test_missing_required_fields() -> None:
    report = validate_matter(MatterDraft(), context())
    assert "R-DOC-00" in failed(report)
    assert report.submittable is False


def test_title_cannot_be_only_doc_type() -> None:
    report = validate_matter(draft(title="请示"), context())
    assert "R-DOC-01" in failed(report)


def test_short_title_blocked() -> None:
    report = validate_matter(draft(title="停水"), context())
    assert "R-DOC-01" in failed(report)


def test_duplicate_addressee_and_cc() -> None:
    report = validate_matter(draft(addressee=["信息中心"], cc=["信息中心"]), context())
    assert "R-DOC-03" in failed(report)


def test_secret_requires_clearance() -> None:
    report = validate_matter(draft(security_level=SecurityLevel.SECRET), context())
    assert "R-DOC-04" in failed(report)


def test_secret_allowed_with_clearance() -> None:
    binding = BINDING.model_copy(update={"clearance": SecurityLevel.SECRET})
    report = validate_matter(
        draft(security_level=SecurityLevel.SECRET), context(binding=binding)
    )
    assert "R-DOC-04" not in failed(report)
    assert report.submittable is True


def test_emergency_requires_reason() -> None:
    report = validate_matter(draft(urgency=Urgency.EMERGENCY, reason=None), context())
    assert "R-DOC-05" in failed(report)


def test_emergency_request_adds_leader() -> None:
    report = validate_matter(
        draft(urgency=Urgency.EMERGENCY, reason="电梯困人"), context()
    )
    assert report.submittable is True
    assert [node.role for node in report.approval_chain] == [
        "直属主管",
        "部门负责人",
        "公司领导",
    ]


def test_notice_needs_project_or_all_owners() -> None:
    binding = BINDING.model_copy(update={"project_id": None})
    report = validate_matter(
        draft(
            doc_type=DocType.NOTICE,
            title="3 号楼停水通知",
            addressee=["3 号楼业主"],
            project_id=None,
        ),
        context(binding=binding),
    )
    assert "R-DOC-07" in failed(report)


def test_notice_all_owners_without_project_ok() -> None:
    binding = BINDING.model_copy(update={"project_id": None})
    report = validate_matter(
        draft(
            doc_type=DocType.NOTICE,
            title="停水通知",
            addressee=["全体业主"],
            project_id=None,
        ),
        context(binding=binding, source_text="发个通知，主送全体业主，停水"),
    )
    assert "R-DOC-07" not in failed(report)
    assert report.submittable is True


def test_unknown_recipient_blocked() -> None:
    report = validate_matter(draft(addressee=["未知单位"]), context())
    assert "R-DOC-08" in failed(report)


def test_recipients_must_match_source() -> None:
    report = validate_matter(
        draft(addressee=["信息中心"], cc=["项目三部"]),
        context(source_text="写个请示，报信息中心和项目三部"),
    )
    assert "R-DOC-10" in failed(report)


def test_cc_must_match_source() -> None:
    report = validate_matter(
        draft(addressee=["3 号楼全体业主"], cc=[]),
        context(source_text="写个通知，主送 3 号楼全体业主，抄送 3 号楼全体业主"),
    )
    assert "R-DOC-10" in failed(report)


def test_blocking_fields_only_missing_data() -> None:
    item = draft(urgency=Urgency.EMERGENCY, reason=None)
    report = validate_matter(item, context())
    assert blocking_fields(report, item) == ["reason"]
