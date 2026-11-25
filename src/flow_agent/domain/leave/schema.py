"""请假域模型。

约束层只依赖这些模型，不依赖 FastAPI/数据库/LLM。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel, Field

from flow_agent.domain.common.enums import (
    DayPeriod,
    LeaveType,
    SecurityLevel,
    Severity,
)


class EmployeeBinding(BaseModel):
    """外部 Actor 对应的办公身份。"""

    employee_no: str
    dept_id: str
    position_id: str
    project_id: str | None = None
    approver_actor_id: str
    dept_head_actor_id: str | None = None
    hr_actor_id: str | None = None
    hr_head_actor_id: str | None = None
    leader_actor_id: str | None = None
    clearance: SecurityLevel = SecurityLevel.INTERNAL


class DateRange(BaseModel):
    """一段日期；用于已有请假、值守期、排班冲突。"""

    start: date
    end: date
    leave_type: LeaveType | None = None
    status: str = "APPROVED"
    reason: str | None = None

    def overlaps(self, start: date, end: date) -> bool:
        return self.start <= end and start <= self.end


class WorkCalendar(BaseModel):
    """工作日历；节假日与调休由数据驱动，不写死。"""

    holidays: list[date] = Field(default_factory=list)
    workdays_override: list[date] = Field(default_factory=list)

    def is_workday(self, day: date) -> bool:
        if day in self.workdays_override:
            return True
        if day in self.holidays:
            return False
        return day.weekday() < 5

    def workdays_between(self, start: date, end: date) -> int:
        if start > end:
            return 0
        return sum(
            1
            for offset in range((end - start).days + 1)
            if self.is_workday(start + timedelta(days=offset))
        )

    def expected_duration(
        self,
        start: date,
        end: date,
        start_period: DayPeriod | None,
        end_period: DayPeriod | None,
    ) -> Decimal:
        """按工作日与半日口径计算天数。

        规则：先算工作日天数，再扣首日 PM、末日 AM 的半天。
        """

        days = self.workdays_between(start, end)
        if days == 0:
            return Decimal("0")
        duration = Decimal(days)
        if start_period == DayPeriod.PM:
            duration -= Decimal("0.5")
        if end_period == DayPeriod.AM:
            duration -= Decimal("0.5")
        return max(duration, Decimal("0"))


class RuleConfig(BaseModel):
    """可配置规则参数；P1 用默认值，P2 可按项目/假种扩展。"""

    min_unit_days: Decimal = Decimal("0.5")
    sick_proof_threshold_days: Decimal = Decimal("1")
    handover_threshold_days: Decimal = Decimal("3")
    notice_days: dict[LeaveType, int] = Field(
        default_factory=lambda: {LeaveType.ANNUAL: 3}
    )
    max_consecutive_days: dict[LeaveType, Decimal] = Field(
        default_factory=lambda: {
            LeaveType.ANNUAL: Decimal("15"),
            LeaveType.SICK: Decimal("30"),
            LeaveType.PERSONAL: Decimal("5"),
            LeaveType.COMPENSATORY: Decimal("5"),
            LeaveType.MARRIAGE: Decimal("3"),
            LeaveType.MATERNITY: Decimal("98"),
            LeaveType.PATERNITY: Decimal("15"),
            LeaveType.BEREAVEMENT: Decimal("3"),
        }
    )


class LeaveContext(BaseModel):
    """规则执行上下文：时间、组织、余额、已有假期、项目在岗。"""

    now: datetime
    timezone: str = "Asia/Shanghai"
    binding: EmployeeBinding
    calendar: WorkCalendar = Field(default_factory=WorkCalendar)
    leave_balance: dict[LeaveType, Decimal] = Field(default_factory=dict)
    existing_leaves: list[DateRange] = Field(default_factory=list)
    project_staff_count: int = 0
    project_min_staffing: int = 0
    # key 用 ISO 日期字符串，避免 YAML 键类型歧义。
    project_on_leave: dict[str, int] = Field(default_factory=dict)
    duty_periods: list[DateRange] = Field(default_factory=list)
    shift_conflicts: list[DateRange] = Field(default_factory=list)
    attachments: list[str] = Field(default_factory=list)
    directory: dict[str, str] = Field(default_factory=dict)
    # 原始用户输入；用于字段来源证据校验（不得编造日期/时段/人员/附件）。
    source_text: str | None = None
    rules: RuleConfig = Field(default_factory=RuleConfig)

    def on_leave_count(self, day: date) -> int:
        return int(self.project_on_leave.get(day.isoformat(), 0))


class LeaveDraft(BaseModel):
    """抽取层产出的候选单据；字段可为空，规则层决定能否提交。"""

    leave_type: LeaveType | None = None
    start_date: date | None = None
    end_date: date | None = None
    start_period: DayPeriod | None = None
    end_period: DayPeriod | None = None
    duration_days: Decimal | None = None
    reason: str | None = None
    handover_actor_id: str | None = None
    attachment_ids: list[str] = Field(default_factory=list)
    retroactive: bool = False

    def non_empty_fields(self) -> dict[str, object]:
        return {
            key: value
            for key, value in self.model_dump().items()
            if value is not None and value != [] and value is not False
        }


class ApprovalNode(BaseModel):
    seq: int
    role: str
    actor_id: str | None = None


class RuleOutcome(BaseModel):
    rule_code: str
    severity: Severity
    ok: bool
    message: str
    field: str | None = None


class ValidationReport(BaseModel):
    outcomes: list[RuleOutcome]
    approval_chain: list[ApprovalNode] = Field(default_factory=list)
    computed_duration: Decimal | None = None

    @property
    def blocking(self) -> bool:
        return any(
            not outcome.ok and outcome.severity == Severity.BLOCK
            for outcome in self.outcomes
        )

    @property
    def submittable(self) -> bool:
        return not self.blocking

    @property
    def failed_codes(self) -> set[str]:
        return {outcome.rule_code for outcome in self.outcomes if not outcome.ok}

    @property
    def warnings(self) -> list[RuleOutcome]:
        return [
            outcome
            for outcome in self.outcomes
            if not outcome.ok and outcome.severity == Severity.WARN
        ]
