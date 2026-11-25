"""采购/维修立项硬规则。"""

from __future__ import annotations

from flow_agent.domain.common.enums import Severity
from flow_agent.domain.leave.schema import ApprovalNode, RuleOutcome, ValidationReport
from flow_agent.domain.purchase.schema import PurchaseContext, PurchaseDraft


def validate_purchase(
    draft: PurchaseDraft, context: PurchaseContext
) -> ValidationReport:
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
    if draft.purchase_type is None:
        missing.append("purchase_type")
    if not draft.item:
        missing.append("item")
    if draft.amount is None:
        missing.append("amount")
    if not draft.supplier:
        missing.append("supplier")
    add(
        "R-CG-00",
        not missing,
        "必填字段完整" if not missing else "缺少必填字段：" + ",".join(missing),
        missing[0] if missing else None,
    )

    if draft.amount is None:
        add("R-CG-01", True, "金额缺失，R-CG-00 已拦截")
    elif draft.amount <= 0:
        add("R-CG-01", False, "金额必须大于 0", "amount")
    else:
        add("R-CG-01", True, "金额合法")

    if draft.amount is None:
        add("R-CG-02", True, "金额缺失，跳过比价")
    elif draft.amount > context.quote_threshold and draft.quote_count < 2:
        add(
            "R-CG-02",
            False,
            f"金额超过 {context.quote_threshold} 元，至少需要 2 家比价",
            "quote_count",
        )
    else:
        add("R-CG-02", True, "比价满足")

    if not draft.supplier:
        add("R-CG-03", True, "供应商缺失，R-CG-00 已拦截")
    elif (
        context.approved_suppliers and draft.supplier not in context.approved_suppliers
    ):
        add("R-CG-03", False, f"供应商未准入：{draft.supplier}", "supplier")
    else:
        add("R-CG-03", True, "供应商可用")

    if draft.emergency and not draft.reason:
        add("R-CG-04", False, "紧急采购必须说明原因", "reason")
    else:
        add("R-CG-04", True, "紧急程度校验通过")

    if draft.budget_code:
        limit = context.budget_limits.get(draft.budget_code)
        if limit is None:
            add("R-CG-05", False, f"预算科目不存在：{draft.budget_code}", "budget_code")
        elif draft.amount is not None and draft.amount > limit:
            add(
                "R-CG-05",
                False,
                f"金额超过预算科目上限 {limit}",
                "amount",
            )
        else:
            add("R-CG-05", True, "预算科目合法")
    else:
        add("R-CG-05", True, "未指定预算科目")

    chain: list[ApprovalNode] = []
    if context.binding.approver_actor_id:
        chain.append(
            ApprovalNode(
                seq=1, role="直属主管", actor_id=context.binding.approver_actor_id
            )
        )
    if draft.amount is not None and draft.amount >= context.quote_threshold:
        if context.binding.dept_head_actor_id:
            chain.append(
                ApprovalNode(
                    seq=len(chain) + 1,
                    role="部门负责人",
                    actor_id=context.binding.dept_head_actor_id,
                )
            )
    if draft.amount is not None and draft.amount >= context.quote_threshold * 2:
        if context.binding.leader_actor_id:
            chain.append(
                ApprovalNode(
                    seq=len(chain) + 1,
                    role="公司领导",
                    actor_id=context.binding.leader_actor_id,
                )
            )
    outcomes.append(
        RuleOutcome(
            rule_code="R-CG-06",
            severity=Severity.DERIVE,
            ok=True,
            message="审批链：" + " → ".join(node.role for node in chain),
        )
    )
    return ValidationReport(outcomes=outcomes, approval_chain=chain)


def blocking_fields(report, draft) -> list[str]:
    failed = {item.rule_code for item in report.outcomes if not item.ok}
    if "R-CG-00" not in failed:
        return []
    fields: list[str] = []
    if draft.purchase_type is None:
        fields.append("purchase_type")
    if not draft.item:
        fields.append("item")
    if draft.amount is None:
        fields.append("amount")
    if not draft.supplier:
        fields.append("supplier")
    return fields
