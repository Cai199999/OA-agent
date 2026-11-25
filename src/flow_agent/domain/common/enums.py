"""通用枚举。

枚举值全部大写，便于 LLM 输出、YAML 数据和数据库存储保持一致。
"""

from enum import StrEnum


class FormType(StrEnum):
    LEAVE = "LEAVE"
    MATTER = "MATTER"
    MEETING = "MEETING"
    SEAL = "SEAL"
    PURCHASE = "PURCHASE"
    NOTICE = "NOTICE"
    ARCHIVE = "ARCHIVE"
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


class RequestStatus(StrEnum):
    DRAFT = "DRAFT"
    VALIDATED = "VALIDATED"
    SUBMITTED = "SUBMITTED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    RETURNED = "RETURNED"
    CANCELLED = "CANCELLED"
    CLOSED = "CLOSED"


class NodeStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    RETURNED = "RETURNED"
    SKIPPED = "SKIPPED"


class EvidenceSource(StrEnum):
    MODEL = "MODEL"
    RULE = "RULE"
    CONTEXT = "CONTEXT"
    HUMAN = "HUMAN"


class DocType(StrEnum):
    NOTICE = "NOTICE"
    REQUEST = "REQUEST"
    REPORT = "REPORT"
    LETTER = "LETTER"
    MINUTES = "MINUTES"
    OPINION = "OPINION"


class SecurityLevel(StrEnum):
    PUBLIC = "PUBLIC"
    INTERNAL = "INTERNAL"
    SECRET = "SECRET"


class Urgency(StrEnum):
    NORMAL = "NORMAL"
    URGENT = "URGENT"
    EMERGENCY = "EMERGENCY"


class SealType(StrEnum):
    OFFICIAL = "OFFICIAL"
    CONTRACT = "CONTRACT"
    FINANCE = "FINANCE"
    LEGAL = "LEGAL"


class PurchaseType(StrEnum):
    PURCHASE = "PURCHASE"
    REPAIR = "REPAIR"


class NoticeScope(StrEnum):
    PROJECT = "PROJECT"
    BUILDING = "BUILDING"
    ALL = "ALL"


class ArchiveDocType(StrEnum):
    CONTRACT = "CONTRACT"
    REPORT = "REPORT"
    NOTICE = "NOTICE"
    MINUTES = "MINUTES"
    OTHER = "OTHER"
