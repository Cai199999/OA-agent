"""公文体要素硬规则（纯函数）。"""

from __future__ import annotations

import re

from flow_agent.domain.common.enums import DocType, SecurityLevel, Severity, Urgency
from flow_agent.domain.leave.schema import (
    ApprovalNode,
    EmployeeBinding,
    RuleOutcome,
    ValidationReport,
)
from flow_agent.domain.matter.schema import (
    MatterContext,
    MatterDraft,
    MatterRuleConfig,
)

_DOC_LABEL = {
    DocType.NOTICE: "通知",
    DocType.REQUEST: "请示",
    DocType.REPORT: "报告",
    DocType.LETTER: "函",
    DocType.MINUTES: "纪要",
    DocType.OPINION: "意见",
}
_SECURITY_RANK = {
    SecurityLevel.PUBLIC: 0,
    SecurityLevel.INTERNAL: 1,
    SecurityLevel.SECRET: 2,
}
_DOC_NUMBER_RE = re.compile(r"^.+〔\d{4}〕\d{3,6}号$")
_RECIPIENT_HINTS = ("全体", "业主", "领导", "公司")


def blocking_fields(report: ValidationReport, draft: MatterDraft) -> list[str]:
    """只返回“缺字段”类阻塞；密级/重复等字段存在但非法的规则不列入 missing。"""

    failed = {
        outcome.rule_code
        for outcome in report.outcomes
        if not outcome.ok and outcome.severity.value == "BLOCK"
    }
    fields: list[str] = []

    def add(field: str) -> None:
        if field not in fields:
            fields.append(field)

    if "R-DOC-00" in failed:
        if draft.doc_type is None:
            add("doc_type")
        if not draft.title:
            add("title")
        if not draft.addressee:
            add("addressee")
        if draft.security_level is None:
            add("security_level")
    if "R-DOC-05" in failed:
        add("reason")
    return fields


def _parse_marked_recipients(text: str, marker: str) -> list[str] | None:
    pattern = rf"(?:^|[，,。；;\s]){marker}([^，,。；;]+)"
    match = re.search(pattern, text)
    if not match:
        return None
    return [
        item.strip()
        for item in re.split(r"[和、,，及]", match.group(1))
        if item.strip()
    ]


def _outcome(
    code: str, severity: Severity, ok: bool, message: str, field: str | None = None
) -> RuleOutcome:
    return RuleOutcome(
        rule_code=code, severity=severity, ok=ok, message=message, field=field
    )


def derive_matter_approval_chain(
    draft: MatterDraft, binding: EmployeeBinding
) -> list[ApprovalNode]:
    nodes: list[ApprovalNode] = []

    def add(role: str, actor_id: str | None) -> None:
        if actor_id:
            nodes.append(ApprovalNode(seq=len(nodes) + 1, role=role, actor_id=actor_id))

    add("直属主管", binding.approver_actor_id)
    if (
        draft.doc_type
        in {DocType.REQUEST, DocType.REPORT, DocType.NOTICE, DocType.LETTER}
        or draft.security_level != SecurityLevel.PUBLIC
    ):
        add("部门负责人", binding.dept_head_actor_id)
    if draft.security_level == SecurityLevel.SECRET:
        add("保密负责人", binding.hr_head_actor_id)
    if draft.doc_type == DocType.REQUEST and draft.urgency == Urgency.EMERGENCY:
        add("公司领导", binding.leader_actor_id)
    return nodes


def validate_matter(
    draft: MatterDraft,
    context: MatterContext,
    rules: MatterRuleConfig | None = None,
) -> ValidationReport:
    cfg = rules or context.rules
    outcomes: list[RuleOutcome] = []

    def add(
        code: str,
        severity: Severity,
        ok: bool,
        message: str,
        field: str | None = None,
    ) -> None:
        outcomes.append(_outcome(code, severity, ok, message, field))

    # R-DOC-00 必填
    missing: list[str] = []
    if draft.doc_type is None:
        missing.append("doc_type")
    if not draft.title:
        missing.append("title")
    if not draft.addressee:
        missing.append("addressee")
    if draft.security_level is None:
        missing.append("security_level")
    add(
        "R-DOC-00",
        Severity.BLOCK,
        not missing,
        "必填字段完整" if not missing else "缺少必填字段：" + ",".join(missing),
        field=missing[0] if missing else None,
    )

    # R-DOC-01 标题
    title = (draft.title or "").strip()
    if not title:
        add("R-DOC-01", Severity.BLOCK, True, "标题缺失，R-DOC-00 已拦截")
    elif len(title) < cfg.title_min:
        add(
            "R-DOC-01",
            Severity.BLOCK,
            False,
            f"标题过短，至少 {cfg.title_min} 个字符",
            field="title",
        )
    elif len(title) > cfg.title_max:
        add(
            "R-DOC-01",
            Severity.BLOCK,
            False,
            f"标题过长，最多 {cfg.title_max} 个字符",
            field="title",
        )
    elif draft.doc_type and title == _DOC_LABEL.get(draft.doc_type):
        add(
            "R-DOC-01",
            Severity.BLOCK,
            False,
            "标题不能只有文种，需包含事由",
            field="title",
        )
    else:
        add("R-DOC-01", Severity.BLOCK, True, "标题合法")

    # R-DOC-02 请示只能一个主送
    if draft.doc_type == DocType.REQUEST and len(draft.addressee) != 1:
        add(
            "R-DOC-02",
            Severity.BLOCK,
            False,
            "请示只能有 1 个主送单位",
            field="addressee",
        )
    elif len(draft.addressee) > cfg.max_addressee:
        add(
            "R-DOC-02",
            Severity.BLOCK,
            False,
            f"主送单位最多 {cfg.max_addressee} 个",
            field="addressee",
        )
    else:
        add("R-DOC-02", Severity.BLOCK, True, "主送数量合法")

    # R-DOC-03 主送/抄送重复与数量
    if len(set(draft.addressee)) != len(draft.addressee):
        add(
            "R-DOC-03",
            Severity.BLOCK,
            False,
            "主送单位重复",
            field="addressee",
        )
    elif len(set(draft.cc)) != len(draft.cc):
        add("R-DOC-03", Severity.BLOCK, False, "抄送单位重复", field="cc")
    elif set(draft.addressee) & set(draft.cc):
        add(
            "R-DOC-03",
            Severity.BLOCK,
            False,
            "抄送不得与主送重复",
            field="cc",
        )
    elif len(draft.cc) > cfg.max_cc:
        add(
            "R-DOC-03",
            Severity.BLOCK,
            False,
            f"抄送单位最多 {cfg.max_cc} 个",
            field="cc",
        )
    else:
        add("R-DOC-03", Severity.BLOCK, True, "主送/抄送关系合法")

    # R-DOC-04 密级不得超权限
    if draft.security_level is None:
        add("R-DOC-04", Severity.BLOCK, True, "密级缺失，R-DOC-00 已拦截")
    elif (
        _SECURITY_RANK[draft.security_level] > _SECURITY_RANK[context.binding.clearance]
    ):
        add(
            "R-DOC-04",
            Severity.BLOCK,
            False,
            f"密级 {draft.security_level.value} 超过本人权限 "
            f"{context.binding.clearance.value}",
            field="security_level",
        )
    else:
        add("R-DOC-04", Severity.BLOCK, True, "密级在权限范围内")

    # R-DOC-05 紧急程度
    if draft.urgency == Urgency.EMERGENCY and not draft.reason:
        add(
            "R-DOC-05",
            Severity.BLOCK,
            False,
            "特急件必须说明紧急原因",
            field="reason",
        )
    else:
        add("R-DOC-05", Severity.BLOCK, True, "紧急程度合法")

    # R-DOC-06 编号（提供时校验格式，未提供时派生模板）
    year = context.now.year
    pattern = f"{context.numbering.dept_code}〔{year}〕{{seq}}号"
    if draft.doc_number and not _DOC_NUMBER_RE.match(draft.doc_number):
        add(
            "R-DOC-06",
            Severity.BLOCK,
            False,
            "文号格式不正确",
            field="doc_number",
        )
    else:
        add(
            "R-DOC-06",
            Severity.DERIVE,
            True,
            f"文号模板：{pattern}（提交时取号）",
        )

    # R-DOC-07 物业公告范围
    project = draft.project_id or context.binding.project_id
    if (
        draft.doc_type == DocType.NOTICE
        and not project
        and not any("全体" in item for item in draft.addressee)
    ):
        add(
            "R-DOC-07",
            Severity.BLOCK,
            False,
            "业主公告需指定项目，或主送“全体”",
            field="project_id",
        )
    else:
        add("R-DOC-07", Severity.BLOCK, True, "公告范围合法")

    # R-DOC-08 主送来源
    if not context.directory:
        add("R-DOC-08", Severity.BLOCK, True, "无单位目录，跳过来源校验")
    else:
        unknown = [
            item
            for item in draft.addressee
            if item not in context.directory
            and not any(hint in item for hint in _RECIPIENT_HINTS)
        ]
        if unknown:
            add(
                "R-DOC-08",
                Severity.BLOCK,
                False,
                "主送单位来源不明：" + "、".join(unknown),
                field="addressee",
            )
        else:
            add("R-DOC-08", Severity.BLOCK, True, "主送来源合法")

    # R-DOC-10 主送/抄送原文依据
    source = context.source_text
    add_mismatch: list[str] | None = None
    cc_mismatch: list[str] | None = None
    if source:
        expected_add = _parse_marked_recipients(
            source, "主送"
        ) or _parse_marked_recipients(source, "报")
        expected_cc = _parse_marked_recipients(source, "抄送")
        if expected_add is not None and sorted(expected_add) != sorted(draft.addressee):
            add_mismatch = expected_add
        if expected_cc is not None and sorted(expected_cc) != sorted(draft.cc):
            cc_mismatch = expected_cc
    if add_mismatch is not None or cc_mismatch is not None:
        detail = []
        if add_mismatch is not None:
            detail.append("主送应为 " + "、".join(add_mismatch))
        if cc_mismatch is not None:
            detail.append("抄送应为 " + "、".join(cc_mismatch))
        add(
            "R-DOC-10",
            Severity.BLOCK,
            False,
            "与原文不一致：" + "；".join(detail),
            field="addressee" if add_mismatch is not None else "cc",
        )
    else:
        add("R-DOC-10", Severity.BLOCK, True, "主送/抄送与原文一致")

    # R-DOC-09 审批链
    chain = derive_matter_approval_chain(draft, context.binding)
    add(
        "R-DOC-09",
        Severity.DERIVE,
        True,
        (
            "审批链：" + " → ".join(node.role for node in chain)
            if chain
            else "无法派生审批链"
        ),
    )

    return ValidationReport(outcomes=outcomes, approval_chain=chain)
