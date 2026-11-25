"""采购/维修立项模型。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from flow_agent.domain.common.enums import PurchaseType
from flow_agent.domain.leave.schema import EmployeeBinding


class PurchaseContext(BaseModel):
    now: datetime
    timezone: str = "Asia/Shanghai"
    binding: EmployeeBinding
    budget_limits: dict[str, Decimal] = Field(default_factory=dict)
    approved_suppliers: list[str] = Field(default_factory=list)
    quote_threshold: Decimal = Decimal("5000")
    source_text: str | None = None


class PurchaseDraft(BaseModel):
    purchase_type: PurchaseType | None = None
    item: str | None = None
    amount: Decimal | None = None
    supplier: str | None = None
    budget_code: str | None = None
    project_id: str | None = None
    emergency: bool = False
    reason: str | None = None
    quote_count: int = 0
