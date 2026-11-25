"""用印申请硬规则。"""

from __future__ import annotations

from flow_agent.domain.common.enums import SealType, Severity
from flow_agent.domain.leave.schema import ApprovalNode, RuleOutcome, ValidationReport
from flow_agent.domain.seal.schema import SealContext, SealDraft


def validate_seal(draft: SealDraft, context: SealContext) -> ValidationReport:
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
    if draft.seal_type is None:
        missing.append("seal_type")
    if not draft.document_name:
        missing.append("document_name")
    if draft.copies is None:
        missing.append("copies")
    if not draft.purpose:
        missing.append("purpose")
    add(
        "R-SZ-00",
        not missing,
        "必填字段完整" if not missing else "缺少必填字段：" + ",".join(missing),
        missing[0] if missing else None,
    )

    if draft.seal_type is None:
        add("R-SZ-01", True, "印章类型缺失，R-SZ-00 已拦截")
    elif draft.seal_type not in context.allowed_seal_types:
        add(
            "R-SZ-01",
            False,
            f"无权使用印章类型：{draft.seal_type.value}",
            "seal_type",
        )
    else:
        add("R-SZ-01", True, "印章类型可用")

    if draft.copies is None:
        add("R-SZ-02", True, "份数缺失，R-SZ-00 已拦截")
    elif draft.copies <= 0 or draft.copies > context.max_copies:
        add(
            "R-SZ-02",
            False,
            f"份数必须在 1-{context.max_copies} 之间",
            "copies",
        )
    else:
        add("R-SZ-02", True, "份数合法")

    if not draft.outbound:
        add("R-SZ-03", True, "不涉及外带")
    elif not draft.destination:
        add("R-SZ-03", False, "外带用印必须填写去向", "destination")
    else:
        add("R-SZ-03", True, "外带去向已填写")

    if draft.seal_type == SealType.CONTRACT and not draft.contract_no:
        add("R-SZ-04", False, "合同章必须填写合同编号", "contract_no")
    else:
        add("R-SZ-04", True, "合同编号校验通过")

    chain: list[ApprovalNode] = []
    if context.binding.approver_actor_id:
        chain.append(
            ApprovalNode(
                seq=1, role="直属主管", actor_id=context.binding.approver_actor_id
            )
        )
    if draft.seal_type in {SealType.FINANCE, SealType.LEGAL, SealType.CONTRACT}:
        if context.binding.dept_head_actor_id:
            chain.append(
                ApprovalNode(
                    seq=len(chain) + 1,
                    role="部门负责人",
                    actor_id=context.binding.dept_head_actor_id,
                )
            )
    if draft.seal_type == SealType.LEGAL and context.binding.hr_head_actor_id:
        chain.append(
            ApprovalNode(
                seq=len(chain) + 1,
                role="法务负责人",
                actor_id=context.binding.hr_head_actor_id,
            )
        )
    outcomes.append(
        RuleOutcome(
            rule_code="R-SZ-05",
            severity=Severity.DERIVE,
            ok=True,
            message="审批链：" + " → ".join(node.role for node in chain),
        )
    )
    return ValidationReport(outcomes=outcomes, approval_chain=chain)


def blocking_fields(report, draft) -> list[str]:
    failed = {item.rule_code for item in report.outcomes if not item.ok}
    if "R-SZ-00" not in failed:
        return []
    fields: list[str] = []
    if draft.seal_type is None:
        fields.append("seal_type")
    if not draft.document_name:
        fields.append("document_name")
    if draft.copies is None:
        fields.append("copies")
    if not draft.purpose:
        fields.append("purpose")
    return fields
