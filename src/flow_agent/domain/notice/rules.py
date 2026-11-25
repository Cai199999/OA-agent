"""公告/通知发布硬规则。"""

from __future__ import annotations

from flow_agent.domain.common.enums import NoticeScope, Severity
from flow_agent.domain.leave.schema import ApprovalNode, RuleOutcome, ValidationReport
from flow_agent.domain.notice.schema import NoticeContext, NoticeDraft


def validate_notice(draft: NoticeDraft, context: NoticeContext) -> ValidationReport:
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
    if not draft.title:
        missing.append("title")
    if draft.scope is None:
        missing.append("scope")
    if draft.valid_from is None:
        missing.append("valid_from")
    if draft.valid_to is None:
        missing.append("valid_to")
    if not draft.channels:
        missing.append("channels")
    add(
        "R-NT-00",
        not missing,
        "必填字段完整" if not missing else "缺少必填字段：" + ",".join(missing),
        missing[0] if missing else None,
    )

    if draft.title and len(draft.title.strip()) < 4:
        add("R-NT-01", False, "标题至少 4 个字符", "title")
    else:
        add("R-NT-01", True, "标题合法")

    project = draft.project_id or context.binding.project_id
    if draft.scope == NoticeScope.ALL:
        add("R-NT-02", True, "全体公告无需项目")
    elif draft.scope in {NoticeScope.PROJECT, NoticeScope.BUILDING} and not project:
        add("R-NT-02", False, "项目/楼栋公告必须指定项目", "project_id")
    elif draft.scope == NoticeScope.BUILDING and not draft.building:
        add("R-NT-02", False, "楼栋公告必须指定楼栋", "building")
    else:
        add("R-NT-02", True, "公告范围合法")

    if draft.valid_from and draft.valid_to:
        if draft.valid_to < draft.valid_from:
            add("R-NT-03", False, "失效日期不能早于生效日期", "valid_to")
        elif draft.valid_to < context.now.date():
            add("R-NT-03", False, "公告已过期", "valid_to")
        else:
            add("R-NT-03", True, "有效期合法")
    else:
        add("R-NT-03", True, "前置字段缺失，跳过有效期")

    unknown = [item for item in draft.channels if item not in context.allowed_channels]
    if unknown:
        add("R-NT-04", False, "不支持的发布渠道：" + "、".join(unknown), "channels")
    else:
        add("R-NT-04", True, "发布渠道合法")

    if draft.content_summary and len(draft.content_summary) < 10:
        add("R-NT-05", False, "公告摘要至少 10 个字符", "content_summary")
    else:
        add("R-NT-05", True, "摘要长度合法")

    chain: list[ApprovalNode] = []
    if context.binding.approver_actor_id:
        chain.append(
            ApprovalNode(
                seq=1, role="直属主管", actor_id=context.binding.approver_actor_id
            )
        )
    if context.binding.dept_head_actor_id:
        chain.append(
            ApprovalNode(
                seq=len(chain) + 1,
                role="部门负责人",
                actor_id=context.binding.dept_head_actor_id,
            )
        )
    outcomes.append(
        RuleOutcome(
            rule_code="R-NT-06",
            severity=Severity.DERIVE,
            ok=True,
            message="审批链：" + " → ".join(node.role for node in chain),
        )
    )
    return ValidationReport(outcomes=outcomes, approval_chain=chain)


def blocking_fields(report, draft) -> list[str]:
    failed = {item.rule_code for item in report.outcomes if not item.ok}
    if "R-NT-00" not in failed:
        return []
    fields: list[str] = []
    if not draft.title:
        fields.append("title")
    if draft.scope is None:
        fields.append("scope")
    if draft.valid_from is None:
        fields.append("valid_from")
    if draft.valid_to is None:
        fields.append("valid_to")
    if not draft.channels:
        fields.append("channels")
    return fields
