"""P2 域自然语言抽取：会议室、用印、采购/维修。"""

from __future__ import annotations

import json
import re
from datetime import date, time
from decimal import Decimal, InvalidOperation
from typing import Any

from openai import OpenAI

from flow_agent.config import Settings, get_settings
from flow_agent.domain.common.enums import FormType, PurchaseType, SealType, Urgency
from flow_agent.eval.dataset import GenericCase
from flow_agent.extraction.leave import Prediction, _extract_json

_SEAL_ALIASES = {
    "公章": SealType.OFFICIAL,
    "公司章": SealType.OFFICIAL,
    "合同章": SealType.CONTRACT,
    "财务章": SealType.FINANCE,
    "法人章": SealType.LEGAL,
    "法务章": SealType.LEGAL,
}
_PURCHASE_ALIASES = {
    "采购": PurchaseType.PURCHASE,
    "购买": PurchaseType.PURCHASE,
    "维修": PurchaseType.REPAIR,
    "抢修": PurchaseType.REPAIR,
}
_URGENCY_ALIASES = {
    "普通": Urgency.NORMAL,
    "一般": Urgency.NORMAL,
    "紧急": Urgency.URGENT,
    "特急": Urgency.EMERGENCY,
}

_SYSTEM = {
    "MEETING": """你是物业 OA 的会议室预约抽取器。只输出 JSON。
字段：room_name、meeting_date(YYYY-MM-DD)、start_time(HH:MM)、end_time(HH:MM)、attendees(整数)、equipment(数组)、project_id、purpose。
规则：相对日期按当前时间解析；只使用给定会议室与设备；不要编造会议室。""",
    "SEAL": """你是物业 OA 的用印申请抽取器。只输出 JSON。
字段：seal_type(OFFICIAL/CONTRACT/FINANCE/LEGAL)、document_name、copies(整数)、purpose、outbound(布尔)、destination、contract_no、project_id、urgency(NORMAL/URGENT/EMERGENCY)。
规则：公章=OFFICIAL，合同章=CONTRACT，财务章=FINANCE，法人章/法务章=LEGAL；外带必须填去向；合同章必须有合同编号。""",
    "PURCHASE": """你是物业 OA 的采购/维修立项抽取器。只输出 JSON。
字段：purchase_type(PURCHASE/REPAIR)、item、amount(数字)、supplier、budget_code、project_id、emergency(布尔)、reason、quote_count(整数)。
规则：采购/购买=PURCHASE，维修/抢修=REPAIR；金额只取数字；紧急采购需要原因。""",
}


def _as_date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None


def _as_time(value: Any) -> time | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    for fmt, candidate in (("%H:%M", text), ("%H:%M:%S", text)):
        try:
            return time.fromisoformat(
                candidate if fmt == "%H:%M:%S" else candidate + ":00"
            )
        except ValueError:
            continue
    return None


def _as_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def _as_decimal(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"true", "1", "yes", "是"}


def _as_list(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, list):
        return [str(item) for item in value if item]
    return [item.strip() for item in re.split(r"[、,，]", str(value)) if item.strip()]


def _as_seal(value: Any) -> SealType | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if text.upper() in SealType.__members__:
        return SealType[text.upper()]
    return _SEAL_ALIASES.get(text)


def _as_purchase(value: Any) -> PurchaseType | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if text.upper() in PurchaseType.__members__:
        return PurchaseType[text.upper()]
    return _PURCHASE_ALIASES.get(text)


def _as_urgency(value: Any) -> Urgency:
    if value in (None, ""):
        return Urgency.NORMAL
    text = str(value).strip()
    if text.upper() in Urgency.__members__:
        return Urgency[text.upper()]
    return _URGENCY_ALIASES.get(text, Urgency.NORMAL)


def normalize_meeting(
    data: dict[str, Any], *, default_project_id: str | None = None
) -> dict[str, Any]:
    fields = data.get("fields") if isinstance(data.get("fields"), dict) else data
    return {
        "room_name": (
            str(fields["room_name"]).strip() if fields.get("room_name") else None
        ),
        "meeting_date": _as_date(fields.get("meeting_date")),
        "start_time": _as_time(fields.get("start_time")),
        "end_time": _as_time(fields.get("end_time")),
        "attendees": _as_int(fields.get("attendees")),
        "equipment": _as_list(fields.get("equipment")),
        "project_id": fields.get("project_id") or default_project_id,
        "purpose": (str(fields["purpose"]).strip() if fields.get("purpose") else None),
    }


def normalize_seal(
    data: dict[str, Any], *, default_project_id: str | None = None
) -> dict[str, Any]:
    fields = data.get("fields") if isinstance(data.get("fields"), dict) else data
    return {
        "seal_type": _as_seal(fields.get("seal_type")),
        "document_name": (
            str(fields["document_name"]).strip()
            if fields.get("document_name")
            else None
        ),
        "copies": _as_int(fields.get("copies")),
        "purpose": (str(fields["purpose"]).strip() if fields.get("purpose") else None),
        "outbound": _as_bool(fields.get("outbound", False)),
        "destination": (
            str(fields["destination"]).strip() if fields.get("destination") else None
        ),
        "contract_no": (
            str(fields["contract_no"]).strip() if fields.get("contract_no") else None
        ),
        "project_id": fields.get("project_id") or default_project_id,
        "urgency": _as_urgency(fields.get("urgency")),
    }


def normalize_purchase(
    data: dict[str, Any], *, default_project_id: str | None = None
) -> dict[str, Any]:
    fields = data.get("fields") if isinstance(data.get("fields"), dict) else data
    return {
        "purchase_type": _as_purchase(fields.get("purchase_type")),
        "item": str(fields["item"]).strip() if fields.get("item") else None,
        "amount": _as_decimal(fields.get("amount")),
        "supplier": (
            str(fields["supplier"]).strip() if fields.get("supplier") else None
        ),
        "budget_code": (
            str(fields["budget_code"]).strip() if fields.get("budget_code") else None
        ),
        "project_id": fields.get("project_id") or default_project_id,
        "emergency": _as_bool(fields.get("emergency", False)),
        "reason": (str(fields["reason"]).strip() if fields.get("reason") else None),
        "quote_count": _as_int(fields.get("quote_count")) or 0,
    }


def build_prompt(domain: str, case: GenericCase) -> str:
    ctx = case.context
    if domain == "MEETING":
        rooms = "\n".join(
            f"- {room.name}：容量 {room.capacity}，设备 {'、'.join(room.equipment) or '无'}，项目 {room.project_id or '共用'}"
            for room in ctx.rooms
        )
        bookings = (
            "\n".join(
                f"- {item.room_name} {item.meeting_date} {item.start_time}-{item.end_time}"
                for item in ctx.bookings
            )
            or "无"
        )
        return f"""当前时间：{case.now.isoformat()}
会议室：
{rooms}
已有预约：
{bookings}
用户输入：{case.input}
请输出 JSON：
{{"form_type":"MEETING","fields":{{"room_name":null,"meeting_date":null,"start_time":null,"end_time":null,"attendees":null,"equipment":[],"project_id":null,"purpose":null}},"missing_fields":[],"submittable":true}}"""
    if domain == "SEAL":
        allowed = "、".join(item.value for item in ctx.allowed_seal_types)
        return f"""当前时间：{case.now.isoformat()}
可用印章类型：{allowed}
最大份数：{ctx.max_copies}
用户输入：{case.input}
请输出 JSON：
{{"form_type":"SEAL","fields":{{"seal_type":null,"document_name":null,"copies":null,"purpose":null,"outbound":false,"destination":null,"contract_no":null,"project_id":null,"urgency":"NORMAL"}},"missing_fields":[],"submittable":true}}"""
    budgets = "、".join(f"{key}={value}" for key, value in ctx.budget_limits.items())
    suppliers = "、".join(ctx.approved_suppliers) or "无"
    return f"""当前时间：{case.now.isoformat()}
预算科目：{budgets}
准入供应商：{suppliers}
比价阈值：{ctx.quote_threshold}
用户输入：{case.input}
请输出 JSON：
{{"form_type":"PURCHASE","fields":{{"purchase_type":null,"item":null,"amount":null,"supplier":null,"budget_code":null,"project_id":null,"emergency":false,"reason":null,"quote_count":0}},"missing_fields":[],"submittable":true}}"""


def postprocess_p2(prediction: Prediction, case: GenericCase) -> Prediction:
    """R3 归一化：显式关键词/金额优先。"""

    fields = dict(prediction.fields)
    text = case.input
    if prediction.form_type == FormType.MEETING:
        if "3 号楼会议室" in text or "3号楼会议室" in text:
            fields["room_name"] = "3号楼会议室"
        if "区域会议室" in text:
            fields["room_name"] = "区域会议室"
        fields["equipment"] = [
            keyword for keyword in ("投影", "视频", "白板") if keyword in text
        ]
        if case.context.binding.project_id:
            fields["project_id"] = case.context.binding.project_id
    elif prediction.form_type == FormType.SEAL:
        for keyword, value in _SEAL_ALIASES.items():
            if keyword in text:
                fields["seal_type"] = value
                break
        if not fields.get("document_name"):
            for keyword in ("合同", "通知", "证明", "授权书", "函", "报表", "承诺书"):
                if keyword in text:
                    fields["document_name"] = keyword
                    break
        if "外带" in text or "带出" in text:
            fields["outbound"] = True
        match = re.search(r"(HT-[A-Za-z0-9]+)", text)
        if match:
            fields["contract_no"] = match.group(1)
    elif prediction.form_type == FormType.PURCHASE:
        if "维修" in text or "抢修" in text:
            fields["purchase_type"] = PurchaseType.REPAIR
        elif "采购" in text or "购买" in text:
            fields["purchase_type"] = PurchaseType.PURCHASE
        item = fields.get("item")
        if isinstance(item, str):
            item = re.sub(r"(维修|采购|两台|三台|一台)$", "", item).strip()
            fields["item"] = item or None
        match = re.search(r"预算\s*(\d+(?:\.\d+)?)", text)
        if match:
            fields["amount"] = Decimal(match.group(1))
        budget = re.search(r"([A-Za-z0-9]+)\s*预算", text)
        if budget:
            fields["budget_code"] = budget.group(1)
        if "紧急" in text:
            fields["emergency"] = True
    return Prediction(
        form_type=prediction.form_type,
        fields=fields,
        missing_fields=prediction.missing_fields,
        submittable=prediction.submittable,
        questions=prediction.questions,
        raw=prediction.raw,
        prompt_tokens=prediction.prompt_tokens,
        completion_tokens=prediction.completion_tokens,
    )


class P2Extractor:
    def __init__(self, domain: str, settings: Settings | None = None) -> None:
        self.domain = domain
        self.settings = settings or get_settings()
        if not self.settings.llm_api_key:
            raise RuntimeError("未配置 LLM_API_KEY，无法运行 P2 评测")
        self.client = OpenAI(
            api_key=self.settings.llm_api_key,
            base_url=self.settings.llm_base_url,
            timeout=self.settings.llm_timeout_seconds,
        )

    def extract(self, case: GenericCase) -> Prediction:
        prompt = build_prompt(self.domain, case)
        messages = [
            {"role": "system", "content": _SYSTEM[self.domain]},
            {"role": "user", "content": prompt},
        ]
        try:
            response = self.client.chat.completions.create(
                model=self.settings.llm_model,
                messages=messages,
                temperature=self.settings.llm_temperature,
                max_tokens=800,
                response_format={"type": "json_object"},
            )
        except Exception:  # noqa: BLE001
            response = self.client.chat.completions.create(
                model=self.settings.llm_model,
                messages=messages,
                temperature=self.settings.llm_temperature,
                max_tokens=800,
            )
        content = response.choices[0].message.content or ""
        data = _extract_json(content)
        default_project = getattr(case.context.binding, "project_id", None)
        if self.domain == "MEETING":
            fields = normalize_meeting(data, default_project_id=default_project)
        elif self.domain == "SEAL":
            fields = normalize_seal(data, default_project_id=default_project)
        else:
            fields = normalize_purchase(data, default_project_id=default_project)
        usage = response.usage
        return Prediction(
            form_type=(
                FormType.MEETING
                if self.domain == "MEETING"
                else FormType.SEAL if self.domain == "SEAL" else FormType.PURCHASE
            ),
            fields=fields,
            missing_fields=_as_list(data.get("missing_fields")),
            submittable=bool(data.get("submittable", False)),
            questions=_as_list(data.get("questions")),
            raw=content,
            prompt_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            completion_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
        )
