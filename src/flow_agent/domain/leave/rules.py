"""请假硬规则（纯函数，无 IO、无 LLM）。

规则编号与 docs/01 对齐；物业场景新增 R-LV-11..13。
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal

from flow_agent.domain.common.enums import DayPeriod, LeaveType, Severity
from flow_agent.domain.leave.schema import (
    ApprovalNode,
    EmployeeBinding,
    LeaveContext,
    LeaveDraft,
    RuleConfig,
    RuleOutcome,
    ValidationReport,
)

_ACTIVE_STATUSES = {"APPROVED", "PENDING", "SUBMITTED"}
_DATE_HINT = re.compile(
    r"(今天|明天|后天|昨天|前天|上周|本周|下周|这周|周[一二三四五六日天]|"
    r"星期[一二三四五六日天]|下个月|本月|这个月|月底|月初|"
    r"\d{1,2}\s*月|\d{1,2}\s*[号日]|\d{4}-\d{1,2}-\d{1,2})"
)
_AM_PM_HINT = re.compile(r"(上午|下午|早上|晚上|清晨|午前|午后)")
_RETRO_HINT = re.compile(r"(补请|补报|补卡|补登|补录|补)")


def _outcome(
    code: str,
    severity: Severity,
    ok: bool,
    message: str,
    field: str | None = None,
) -> RuleOutcome:
    return RuleOutcome(
        rule_code=code,
        severity=severity,
        ok=ok,
        message=message,
        field=field,
    )


def derive_approval_chain(
    duration_days: Decimal | None,
    leave_type: LeaveType | None,
    binding: EmployeeBinding,
) -> list[ApprovalNode]:
    """按天数/假种派生串行审批链。"""

    if duration_days is None:
        return []

    nodes: list[ApprovalNode] = []

    def add(role: str, actor_id: str | None) -> None:
        if actor_id:
            nodes.append(ApprovalNode(seq=len(nodes) + 1, role=role, actor_id=actor_id))

    add("直属主管", binding.approver_actor_id)
    if duration_days > 1:
        add("部门负责人", binding.dept_head_actor_id)
    if duration_days > 3:
        add("HR", binding.hr_actor_id)
    if leave_type == LeaveType.SICK and duration_days > 3:
        add("HR负责人", binding.hr_head_actor_id)
    return nodes


def validate_leave(
    draft: LeaveDraft,
    context: LeaveContext,
    rules: RuleConfig | None = None,
) -> ValidationReport:
    """执行全部请假规则并返回报告。

    约束层不修改 draft；所有判断都是确定性的。
    """

    cfg = rules or context.rules
    outcomes: list[RuleOutcome] = []
    today = context.now.date()

    def add(
        code: str,
        severity: Severity,
        ok: bool,
        message: str,
        field: str | None = None,
    ) -> None:
        outcomes.append(_outcome(code, severity, ok, message, field))

    # R-LV-00 必填字段
    missing: list[str] = []
    if draft.leave_type is None:
        missing.append("leave_type")
    if draft.start_date is None:
        missing.append("start_date")
    if draft.end_date is None:
        missing.append("end_date")
    if draft.duration_days is None:
        missing.append("duration_days")
    if draft.leave_type in {LeaveType.SICK, LeaveType.PERSONAL} and not draft.reason:
        missing.append("reason")
    if draft.duration_days == Decimal("0.5"):
        if draft.start_period is None:
            missing.append("start_period")
        if draft.end_period is None:
            missing.append("end_period")
    add(
        "R-LV-00",
        Severity.BLOCK,
        not missing,
        "必填字段完整" if not missing else "缺少必填字段：" + ",".join(missing),
        field=missing[0] if missing else None,
    )

    # R-LV-01 余额
    if draft.leave_type is None or draft.duration_days is None:
        add("R-LV-01", Severity.BLOCK, True, "前置字段缺失，跳过余额校验")
    else:
        balance = context.leave_balance.get(draft.leave_type)
        if balance is None:
            add(
                "R-LV-01",
                Severity.BLOCK,
                False,
                f"未配置 {draft.leave_type.value} 余额",
                field="leave_type",
            )
        elif draft.duration_days > balance:
            add(
                "R-LV-01",
                Severity.BLOCK,
                False,
                f"{draft.leave_type.value} 余额不足：申请 {draft.duration_days} 天，剩余 {balance} 天",
                field="duration_days",
            )
        else:
            add("R-LV-01", Severity.BLOCK, True, "余额充足")

    # R-LV-02 工作日与天数一致性
    if draft.start_date is None or draft.end_date is None:
        add("R-LV-02", Severity.BLOCK, True, "前置字段缺失，跳过日期校验")
    elif draft.start_date > draft.end_date:
        add(
            "R-LV-02",
            Severity.BLOCK,
            False,
            "开始日期晚于结束日期",
            field="start_date",
        )
    elif not context.calendar.is_workday(draft.start_date):
        add(
            "R-LV-02",
            Severity.BLOCK,
            False,
            f"开始日期不是工作日：{draft.start_date}",
            field="start_date",
        )
    elif not context.calendar.is_workday(draft.end_date):
        add(
            "R-LV-02",
            Severity.BLOCK,
            False,
            f"结束日期不是工作日：{draft.end_date}",
            field="end_date",
        )
    elif draft.duration_days is None:
        expected = context.calendar.expected_duration(
            draft.start_date, draft.end_date, draft.start_period, draft.end_period
        )
        add(
            "R-LV-02",
            Severity.BLOCK,
            False,
            f"缺少天数，按日历应为 {expected} 天",
            field="duration_days",
        )
    else:
        expected = context.calendar.expected_duration(
            draft.start_date, draft.end_date, draft.start_period, draft.end_period
        )
        if draft.duration_days != expected:
            add(
                "R-LV-02",
                Severity.BLOCK,
                False,
                f"天数与日历不一致：填写 {draft.duration_days}，应为 {expected}",
                field="duration_days",
            )
        else:
            add("R-LV-02", Severity.BLOCK, True, "工作日与天数一致")

    # R-LV-03 最小单位与半日
    if draft.duration_days is None:
        add("R-LV-03", Severity.BLOCK, True, "前置字段缺失，跳过单位校验")
    elif draft.duration_days <= 0:
        add(
            "R-LV-03",
            Severity.BLOCK,
            False,
            "请假天数必须大于 0",
            field="duration_days",
        )
    elif draft.duration_days % cfg.min_unit_days != 0:
        add(
            "R-LV-03",
            Severity.BLOCK,
            False,
            f"最小请假单位为 {cfg.min_unit_days} 天",
            field="duration_days",
        )
    elif draft.duration_days == Decimal("0.5"):
        if draft.start_date != draft.end_date:
            add(
                "R-LV-03",
                Severity.BLOCK,
                False,
                "半天假必须在同一天",
                field="duration_days",
            )
        elif (
            draft.start_period not in {DayPeriod.AM, DayPeriod.PM}
            or draft.end_period not in {DayPeriod.AM, DayPeriod.PM}
            or draft.start_period != draft.end_period
        ):
            add(
                "R-LV-03",
                Severity.BLOCK,
                False,
                "半天假必须明确上午或下午",
                field="start_period",
            )
        else:
            add("R-LV-03", Severity.BLOCK, True, "半天口径正确")
    else:
        add("R-LV-03", Severity.BLOCK, True, "请假单位合法")

    # R-LV-04 不允许过去（补请除外）
    if draft.start_date is None:
        add("R-LV-04", Severity.BLOCK, True, "前置字段缺失，跳过日期范围校验")
    elif draft.start_date < today:
        if not draft.retroactive:
            add(
                "R-LV-04",
                Severity.BLOCK,
                False,
                "开始日期早于今天；补请需标记 retroactive",
                field="start_date",
            )
        elif not draft.reason:
            add(
                "R-LV-04",
                Severity.BLOCK,
                False,
                "补请必须填写原因",
                field="reason",
            )
        else:
            add("R-LV-04", Severity.BLOCK, True, "补请已标记且有原因")
    else:
        add("R-LV-04", Severity.BLOCK, True, "未申请过去日期")

    # R-LV-05 不重叠
    if draft.start_date is None or draft.end_date is None:
        add("R-LV-05", Severity.BLOCK, True, "前置字段缺失，跳过重叠校验")
    else:
        conflicts = [
            leave
            for leave in context.existing_leaves
            if leave.status.upper() in _ACTIVE_STATUSES
            and leave.overlaps(draft.start_date, draft.end_date)
        ]
        if conflicts:
            add(
                "R-LV-05",
                Severity.BLOCK,
                False,
                f"与已有请假重叠：{conflicts[0].start}~{conflicts[0].end}",
                field="start_date",
            )
        else:
            add("R-LV-05", Severity.BLOCK, True, "无重叠")

    # R-LV-06 连续上限
    if draft.leave_type is None or draft.duration_days is None:
        add("R-LV-06", Severity.BLOCK, True, "前置字段缺失，跳过连续上限校验")
    else:
        max_days = cfg.max_consecutive_days.get(draft.leave_type)
        if max_days is not None and draft.duration_days > max_days:
            add(
                "R-LV-06",
                Severity.BLOCK,
                False,
                f"{draft.leave_type.value} 连续上限 {max_days} 天，申请 {draft.duration_days} 天",
                field="duration_days",
            )
        else:
            add("R-LV-06", Severity.BLOCK, True, "未超过连续上限")

    # R-LV-07 通知期（WARN）
    if (
        draft.leave_type != LeaveType.ANNUAL
        or draft.duration_days is None
        or draft.start_date is None
        or draft.duration_days <= 3
    ):
        add("R-LV-07", Severity.WARN, True, "不触发年假通知期")
    else:
        required = cfg.notice_days.get(LeaveType.ANNUAL, 0)
        notice = context.calendar.workdays_between(
            today, draft.start_date - timedelta(days=1)
        )
        if notice < required:
            add(
                "R-LV-07",
                Severity.WARN,
                False,
                f"年假超过 3 天需提前 {required} 个工作日；当前 {notice} 个",
                field="start_date",
            )
        else:
            add("R-LV-07", Severity.WARN, True, "通知期满足")

    # R-LV-08 病假证明
    if (
        draft.leave_type != LeaveType.SICK
        or draft.duration_days is None
        or draft.duration_days <= cfg.sick_proof_threshold_days
    ):
        add("R-LV-08", Severity.BLOCK, True, "不触发病假证明")
    elif not draft.attachment_ids:
        add(
            "R-LV-08",
            Severity.BLOCK,
            False,
            f"病假超过 {cfg.sick_proof_threshold_days} 天需上传证明",
            field="attachment_ids",
        )
    else:
        add("R-LV-08", Severity.BLOCK, True, "病假证明已提供")

    # R-LV-09 交接人
    if (
        draft.duration_days is None
        or draft.duration_days <= cfg.handover_threshold_days
    ):
        add("R-LV-09", Severity.BLOCK, True, "不触发交接人")
    elif not draft.handover_actor_id:
        add(
            "R-LV-09",
            Severity.BLOCK,
            False,
            f"连续超过 {cfg.handover_threshold_days} 天需指定交接人",
            field="handover_actor_id",
        )
    else:
        add("R-LV-09", Severity.BLOCK, True, "交接人已指定")

    # R-LV-10 审批链（派生，不阻塞）
    chain = derive_approval_chain(
        draft.duration_days, draft.leave_type, context.binding
    )
    add(
        "R-LV-10",
        Severity.DERIVE,
        True,
        (
            "审批链：" + " → ".join(node.role for node in chain)
            if chain
            else "无法派生审批链"
        ),
    )

    # R-LV-11 项目最低在岗人数
    if (
        draft.start_date is None
        or draft.end_date is None
        or context.project_min_staffing <= 0
        or context.project_staff_count <= 0
    ):
        add("R-LV-11", Severity.BLOCK, True, "未配置项目在岗约束，跳过")
    else:
        day = draft.start_date
        shortage: date | None = None
        while day <= draft.end_date:
            if context.calendar.is_workday(day):
                on_leave = context.on_leave_count(day) + 1
                if (
                    context.project_staff_count - on_leave
                    < context.project_min_staffing
                ):
                    shortage = day
                    break
            day += timedelta(days=1)
        if shortage is not None:
            add(
                "R-LV-11",
                Severity.BLOCK,
                False,
                f"{shortage} 项目在岗人数不足（需要至少 {context.project_min_staffing} 人）",
                field="start_date",
            )
        else:
            add("R-LV-11", Severity.BLOCK, True, "项目在岗人数满足")

    # R-LV-12 值守期
    if draft.start_date is None or draft.end_date is None:
        add("R-LV-12", Severity.BLOCK, True, "前置字段缺失，跳过值守期校验")
    else:
        duty = next(
            (
                period
                for period in context.duty_periods
                if period.overlaps(draft.start_date, draft.end_date)
            ),
            None,
        )
        if duty is not None:
            add(
                "R-LV-12",
                Severity.BLOCK,
                False,
                f"与值守期冲突：{duty.start}~{duty.end} {duty.reason or ''}".strip(),
                field="start_date",
            )
        else:
            add("R-LV-12", Severity.BLOCK, True, "无值守期冲突")

    # R-LV-13 排班冲突
    if draft.start_date is None or draft.end_date is None:
        add("R-LV-13", Severity.BLOCK, True, "前置字段缺失，跳过排班校验")
    else:
        conflict = next(
            (
                item
                for item in context.shift_conflicts
                if item.overlaps(draft.start_date, draft.end_date)
            ),
            None,
        )
        if conflict is not None:
            add(
                "R-LV-13",
                Severity.BLOCK,
                False,
                f"与排班冲突：{conflict.start}~{conflict.end}",
                field="start_date",
            )
        else:
            add("R-LV-13", Severity.BLOCK, True, "无排班冲突")

    # R-LV-14 日期来源证据：输入没有任何日期线索时，不得编造日期
    if not context.source_text:
        add("R-LV-14", Severity.BLOCK, True, "无原始输入，跳过日期证据校验")
    elif (draft.start_date or draft.end_date) and not _DATE_HINT.search(
        context.source_text
    ):
        add(
            "R-LV-14",
            Severity.BLOCK,
            False,
            "输入没有日期依据，不得编造日期",
            field="start_date",
        )
    else:
        add("R-LV-14", Severity.BLOCK, True, "日期有来源依据")

    # R-LV-15 半天时段证据：说了半天但没说上午/下午时，不得替用户选
    if not context.source_text or draft.duration_days != Decimal("0.5"):
        add("R-LV-15", Severity.BLOCK, True, "不触发半天时段证据校验")
    elif "半天" in context.source_text and not _AM_PM_HINT.search(context.source_text):
        add(
            "R-LV-15",
            Severity.BLOCK,
            False,
            "半天必须明确上午或下午，不得猜",
            field="start_period",
        )
    else:
        add("R-LV-15", Severity.BLOCK, True, "半天时段有来源依据")

    # R-LV-16 补请来源证据：retroactive 必须有“补请/补报”等依据
    if not context.source_text or not draft.retroactive:
        add("R-LV-16", Severity.BLOCK, True, "不触发补请证据校验")
    elif not _RETRO_HINT.search(context.source_text):
        add(
            "R-LV-16",
            Severity.BLOCK,
            False,
            "输入没有补请依据，不得标记补请",
            field="retroactive",
        )
    else:
        add("R-LV-16", Severity.BLOCK, True, "补请有来源依据")

    # R-LV-17 人员/附件来源：只能来自目录与已上传附件
    has_evidence_sources = bool(
        context.source_text or context.attachments or context.directory
    )
    unknown_handover = bool(
        draft.handover_actor_id
        and context.directory
        and draft.handover_actor_id not in context.directory.values()
    )
    unknown_attachments = [
        item
        for item in draft.attachment_ids
        if has_evidence_sources and item not in context.attachments
    ]
    if not has_evidence_sources:
        add("R-LV-17", Severity.BLOCK, True, "无来源上下文，跳过人员/附件校验")
    elif unknown_handover or unknown_attachments:
        add(
            "R-LV-17",
            Severity.BLOCK,
            False,
            "交接人或附件来源不明："
            + ("交接人 " if unknown_handover else "")
            + (",".join(unknown_attachments) if unknown_attachments else ""),
            field="handover_actor_id" if unknown_handover else "attachment_ids",
        )
    else:
        add("R-LV-17", Severity.BLOCK, True, "人员/附件来源合法")

    computed = None
    if draft.start_date and draft.end_date:
        computed = context.calendar.expected_duration(
            draft.start_date, draft.end_date, draft.start_period, draft.end_period
        )

    return ValidationReport(
        outcomes=outcomes,
        approval_chain=chain,
        computed_duration=computed,
    )
