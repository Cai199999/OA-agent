"""通用枚举。

枚举值全部大写，便于 LLM 输出、YAML 数据和数据库存储保持一致。
"""

from enum import StrEnum


class FormType(StrEnum):
    LEAVE = "LEAVE"
    MATTER = "MATTER"
    QUERY = "QUERY"
    UNKNOWN = "UNKNOWN"


class LeaveType(StrEnum):
    ANNUAL = "ANNUAL"
    SICK = "SICK"
    PERSONAL = "PERSONAL"
    COMPENSATORY = "COMPENSATORY"
    MARRIAGE = "MARRIAGE"
    MATERNITY = "MATERNITY"
    PATERNITY = "PATERNITY"
    BEREAVEMENT = "BEREAVEMENT"


class DayPeriod(StrEnum):
    AM = "AM"
    PM = "PM"
    FULL = "FULL"


class Severity(StrEnum):
    BLOCK = "BLOCK"
    WARN = "WARN"
    DERIVE = "DERIVE"
