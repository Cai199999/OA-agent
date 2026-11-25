"""会议室预约硬规则。"""

from __future__ import annotations

import re
from datetime import datetime

from flow_agent.domain.common.enums import Severity
from flow_agent.domain.leave.schema import (
    ApprovalNode,
    RuleOutcome,
    ValidationReport,
)
from flow_agent.domain.meeting.schema import MeetingContext, MeetingDraft

_ACTIVE = {"APPROVED", "PENDING", "SUBMITTED"}
_TIME_HINT = re.compile(r"(\d{1,2}\s*[点:：]|上午|下午|中午|晚上)")


def validate_meeting(draft: MeetingDraft, context: MeetingContext) -> ValidationReport:
    outcomes: list[RuleOutcome] = []

    def add(
        code: str,
        ok: bool,
        message: str,
        field: str | None = None,
        severity: Severity = Severity.BLOCK,
    ) -> None:
        outcomes.append(
            RuleOutcome(
                rule_code=code,
                severity=severity,
                ok=ok,
                message=message,
                field=field,
            )
        )

    # R-MT-00 必填
    missing: list[str] = []
    if not draft.room_name:
        missing.append("room_name")
    if draft.meeting_date is None:
        missing.append("meeting_date")
    if draft.start_time is None:
        missing.append("start_time")
    if draft.end_time is None:
        missing.append("end_time")
    if draft.attendees is None:
        missing.append("attendees")
    add(
        "R-MT-00",
        not missing,
        "必填字段完整" if not missing else "缺少必填字段：" + ",".join(missing),
        missing[0] if missing else None,
    )

    # R-MT-01 时间顺序
    if draft.start_time is None or draft.end_time is None:
        add("R-MT-01", True, "前置字段缺失，跳过时间顺序")
    elif draft.start_time >= draft.end_time:
        add("R-MT-01", False, "开始时间必须早于结束时间", "start_time")
    else:
        add("R-MT-01", True, "时间顺序合法")

    # R-MT-02 会议室存在
    room = next((item for item in context.rooms if item.name == draft.room_name), None)
    if not draft.room_name:
        add("R-MT-02", True, "会议室缺失，R-MT-00 已拦截")
    elif room is None:
        add("R-MT-02", False, f"会议室不存在：{draft.room_name}", "room_name")
    else:
        add("R-MT-02", True, "会议室存在")

    # R-MT-03 容量
    if room is None or draft.attendees is None:
        add("R-MT-03", True, "前置字段缺失，跳过容量校验")
    elif draft.attendees <= 0:
        add("R-MT-03", False, "参会人数必须大于 0", "attendees")
    elif draft.attendees > room.capacity:
        add(
            "R-MT-03",
            False,
            f"参会人数 {draft.attendees} 超过会议室容量 {room.capacity}",
            "attendees",
        )
    else:
        add("R-MT-03", True, "容量满足")

    # R-MT-04 设备
    if room is None:
        add("R-MT-04", True, "前置字段缺失，跳过设备校验")
    else:
        unavailable = [item for item in draft.equipment if item not in room.equipment]
        if unavailable:
            add(
                "R-MT-04",
                False,
                "会议室缺少设备：" + "、".join(unavailable),
                "equipment",
            )
        else:
            add("R-MT-04", True, "设备满足")

    # R-MT-05 时间冲突
    if (
        draft.room_name is None
        or draft.meeting_date is None
        or not (draft.start_time and draft.end_time)
    ):
        add("R-MT-05", True, "前置字段缺失，跳过冲突校验")
    else:
        conflict = next(
            (
                item
                for item in context.bookings
                if item.room_name == draft.room_name
                and item.meeting_date == draft.meeting_date
                and item.status.upper() in _ACTIVE
                and item.start_time < draft.end_time
                and draft.start_time < item.end_time
            ),
            None,
        )
        if conflict:
            add(
                "R-MT-05",
                False,
                f"与已有预约冲突：{conflict.start_time}-{conflict.end_time}",
                "start_time",
            )
        else:
            add("R-MT-05", True, "无时间冲突")

    # R-MT-06 不早于当前时间
    if draft.meeting_date is None or draft.start_time is None:
        add("R-MT-06", True, "前置字段缺失，跳过时间范围")
    else:
        meeting_at = datetime.combine(draft.meeting_date, draft.start_time)
        now = context.now.replace(tzinfo=None)
        if meeting_at < now:
            add("R-MT-06", False, "会议时间早于当前时间", "meeting_date")
        else:
            add("R-MT-06", True, "时间范围合法")

    # R-MT-07 项目归属
    project = context.binding.project_id or draft.project_id
    if room is None:
        add("R-MT-07", True, "前置字段缺失，跳过项目校验")
    elif room.project_id and project and room.project_id != project:
        add(
            "R-MT-07",
            False,
            f"会议室属于项目 {room.project_id}，当前项目 {project}",
            "room_name",
        )
    else:
        add("R-MT-07", True, "项目归属合法")

    # R-MT-09 会议室来源：原文没指定会议室时不得编造
    source = (context.source_text or "").replace(" ", "")
    mentioned = [
        room.name for room in context.rooms if room.name.replace(" ", "") in source
    ]
    if not source or not context.rooms:
        add("R-MT-09", True, "无原文/会议室目录，跳过来源校验")
    elif draft.room_name and mentioned and draft.room_name not in mentioned:
        add(
            "R-MT-09",
            False,
            "会议室与原文不一致",
            "room_name",
        )
    elif draft.room_name and not mentioned:
        add(
            "R-MT-09",
            False,
            "原文未指定会议室，不得编造",
            "room_name",
        )
    else:
        add("R-MT-09", True, "会议室有来源依据")

    # R-MT-10 时间来源：原文没有时间线索时不得编造
    source_text = context.source_text or ""
    if not source_text or not (draft.start_time or draft.end_time):
        add("R-MT-10", True, "无原文/无时间，跳过时间来源校验")
    elif not _TIME_HINT.search(source_text):
        add(
            "R-MT-10",
            False,
            "原文未指定会议时间，不得编造",
            "start_time",
        )
    else:
        add("R-MT-10", True, "会议时间有来源依据")

    # R-MT-08 审批链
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
    add(
        "R-MT-08",
        True,
        "审批链：" + " → ".join(node.role for node in chain),
        severity=Severity.DERIVE,
    )

    return ValidationReport(outcomes=outcomes, approval_chain=chain)


def blocking_fields(report, draft) -> list[str]:
    failed = {item.rule_code for item in report.outcomes if not item.ok}
    if "R-MT-00" not in failed:
        return []
    fields: list[str] = []
    if not draft.room_name:
        fields.append("room_name")
    if draft.meeting_date is None:
        fields.append("meeting_date")
    if draft.start_time is None:
        fields.append("start_time")
    if draft.end_time is None:
        fields.append("end_time")
    if draft.attendees is None:
        fields.append("attendees")
    return fields
