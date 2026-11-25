"""文档归档元数据硬规则。"""

from __future__ import annotations

from flow_agent.domain.common.enums import ArchiveDocType, SecurityLevel, Severity
from flow_agent.domain.archive.schema import ArchiveContext, ArchiveDraft
from flow_agent.domain.leave.schema import ApprovalNode, RuleOutcome, ValidationReport

_MIN_RETENTION = {
    SecurityLevel.PUBLIC: 3,
    SecurityLevel.INTERNAL: 5,
    SecurityLevel.SECRET: 10,
}


def validate_archive(draft: ArchiveDraft, context: ArchiveContext) -> ValidationReport:
    outcomes: list[RuleOutcome] = []

    def add(code: str, ok: bool, message: str, field: str | None = None) -> None:
        outcomes.append(
            RuleOutcome(
                rule_code=code,
                severity=Severity.BLOCK,
                ok=ok,
                message=message,
                field=field,
            )
        )

    missing: list[str] = []
    if not draft.file_name:
        missing.append("file_name")
    if draft.doc_type is None:
        missing.append("doc_type")
    if draft.year is None:
        missing.append("year")
    if draft.security_level is None:
        missing.append("security_level")
    add(
        "R-AR-00",
        not missing,
        "必填字段完整" if not missing else "缺少必填字段：" + ",".join(missing),
        missing[0] if missing else None,
    )

    suffix = ""
    if draft.file_name and "." in draft.file_name:
        suffix = "." + draft.file_name.rsplit(".", 1)[1].lower()
    if not draft.file_name:
        add("R-AR-01", True, "文件名缺失，R-AR-00 已拦截")
    elif suffix not in context.allowed_extensions:
        add(
            "R-AR-01",
            False,
            f"不支持的文件类型：{suffix or '无扩展名'}",
            "file_name",
        )
    else:
        add("R-AR-01", True, "文件类型合法")

    current_year = context.now.year
    if draft.year is None:
        add("R-AR-02", True, "年份缺失，R-AR-00 已拦截")
    elif draft.year < 2000 or draft.year > current_year:
        add(
            "R-AR-02",
            False,
            f"归档年份必须在 2000-{current_year} 之间",
            "year",
        )
    else:
        add("R-AR-02", True, "归档年份合法")

    if draft.security_level is None:
        add("R-AR-03", True, "密级缺失，R-AR-00 已拦截")
    else:
        minimum = _MIN_RETENTION[draft.security_level]
        if draft.retention_years is None:
            add(
                "R-AR-03",
                False,
                f"{draft.security_level.value} 至少保管 {minimum} 年",
                "retention_years",
            )
        elif draft.retention_years < minimum:
            add(
                "R-AR-03",
                False,
                f"保管期限不得少于 {minimum} 年",
                "retention_years",
            )
        else:
            add("R-AR-03", True, "保管期限合法")

    if draft.doc_type in {ArchiveDocType.CONTRACT, ArchiveDocType.REPORT}:
        project = draft.project_id or context.binding.project_id
        if not project:
            add("R-AR-04", False, "合同/报告归档必须关联项目", "project_id")
        else:
            add("R-AR-04", True, "项目关联合法")
    else:
        add("R-AR-04", True, "无需项目关联")

    if not draft.keywords:
        add("R-AR-05", False, "至少需要 1 个关键词", "keywords")
    elif len(draft.keywords) > 10:
        add("R-AR-05", False, "关键词最多 10 个", "keywords")
    else:
        add("R-AR-05", True, "关键词合法")

    chain: list[ApprovalNode] = []
    if context.binding.approver_actor_id:
        chain.append(
            ApprovalNode(
                seq=1, role="直属主管", actor_id=context.binding.approver_actor_id
            )
        )
    if (
        draft.security_level == SecurityLevel.SECRET
        and context.binding.hr_head_actor_id
    ):
        chain.append(
            ApprovalNode(
                seq=len(chain) + 1,
                role="保密负责人",
                actor_id=context.binding.hr_head_actor_id,
            )
        )
    outcomes.append(
        RuleOutcome(
            rule_code="R-AR-06",
            severity=Severity.DERIVE,
            ok=True,
            message="审批链：" + " → ".join(node.role for node in chain),
        )
    )
    return ValidationReport(outcomes=outcomes, approval_chain=chain)


def blocking_fields(report, draft) -> list[str]:
    failed = {item.rule_code for item in report.outcomes if not item.ok}
    if "R-AR-00" not in failed:
        return []
    fields: list[str] = []
    if not draft.file_name:
        fields.append("file_name")
    if draft.doc_type is None:
        fields.append("doc_type")
    if draft.year is None:
        fields.append("year")
    if draft.security_level is None:
        fields.append("security_level")
    return fields
