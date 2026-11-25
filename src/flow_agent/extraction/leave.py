"""请假单抽取（R0 纯模型基线）。

R0 不使用约束层；只把模型输出规范化，用于和规则层（R1+）比较。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from openai import OpenAI

from flow_agent.config import Settings, get_settings
from flow_agent.domain.common.enums import DayPeriod, FormType, LeaveType
from flow_agent.eval.dataset import LeaveCase

_WEEKDAYS = "一二三四五六日"

_LEAVE_ALIASES = {
    "年假": LeaveType.ANNUAL,
    "病假": LeaveType.SICK,
    "事假": LeaveType.PERSONAL,
    "调休": LeaveType.COMPENSATORY,
    "婚假": LeaveType.MARRIAGE,
    "产假": LeaveType.MATERNITY,
    "陪产假": LeaveType.PATERNITY,
    "丧假": LeaveType.BEREAVEMENT,
}

_PERIOD_ALIASES = {
    "上午": DayPeriod.AM,
    "早上": DayPeriod.AM,
    "下午": DayPeriod.PM,
    "全天": DayPeriod.FULL,
    "整天": DayPeriod.FULL,
    "full": DayPeriod.FULL,
    "am": DayPeriod.AM,
    "pm": DayPeriod.PM,
}


@dataclass
class Prediction:
    form_type: FormType
    fields: dict[str, Any]
    missing_fields: list[str] = field(default_factory=list)
    submittable: bool = False
    questions: list[str] = field(default_factory=list)
    raw: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0


SYSTEM_PROMPT = """你是物业 OA 的请假单抽取器。只输出 JSON，不要输出解释或 Markdown。

请把用户输入抽取成请假单候选。字段：
- form_type: LEAVE / QUERY / UNKNOWN
- fields:
  - leave_type: ANNUAL/SICK/PERSONAL/COMPENSATORY/MARRIAGE/MATERNITY/PATERNITY/BEREAVEMENT
  - start_date: YYYY-MM-DD
  - end_date: YYYY-MM-DD
  - start_period: AM/PM/FULL
  - end_period: AM/PM/FULL
  - duration_days: 只计工作日，半日为 0.5
  - reason: 字符串或 null
  - handover_actor_id: 目录中的工号或 null
  - attachment_ids: 附件列表
  - retroactive: 是否补请
- missing_fields: 缺少的字段名数组
- submittable: 仅表示信息是否齐全；不要判断余额、排班、值守、审批
- questions: 需要向用户追问的问题

约束：
1. 日期必须是 YYYY-MM-DD；相对日期按当前时间和工作日历解析。
2. 全天用 FULL；上午 AM；下午 PM；半天时开始/结束时段相同。
3. 事假、病假必须有 reason；病假超过 1 天需要附件；连续超过 3 天需要交接人。
4. 不得编造人员或附件；handover_actor_id 只能来自人员目录，attachment_ids 只能来自附件列表。
5. 信息不全时写入 missing_fields，并把 submittable 设为 false。
6. 只做请假；查询/未知意图可用 QUERY/UNKNOWN。
"""


def _weekday_label(day: date) -> str:
    return f"星期{_WEEKDAYS[day.weekday()]}"


def build_prompt(case: LeaveCase) -> str:
    ctx = case.context
    holidays = ", ".join(day.isoformat() for day in ctx.calendar.holidays) or "无"
    directory = (
        "、".join(f"{name}={actor}" for name, actor in ctx.directory.items()) or "无"
    )
    attachments = "、".join(ctx.attachments) or "无"
    return f"""当前时间：{case.now.isoformat()}（{_weekday_label(case.now.date())}）
时区：{case.timezone}
节假日：{holidays}
员工：{ctx.binding.employee_no}，部门：{ctx.binding.dept_id}，项目：{ctx.binding.project_id or "未分配"}
人员目录：{directory}
已上传附件：{attachments}

用户输入：{case.input}

请输出 JSON：
{{
  "form_type": "LEAVE",
  "fields": {{
    "leave_type": "ANNUAL",
    "start_date": "YYYY-MM-DD",
    "end_date": "YYYY-MM-DD",
    "start_period": "FULL",
    "end_period": "FULL",
    "duration_days": 1,
    "reason": null,
    "handover_actor_id": null,
    "attachment_ids": [],
    "retroactive": false
  }},
  "missing_fields": [],
  "submittable": true,
  "questions": []
}}"""


def _extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.S)
        if not match:
            raise ValueError("模型输出不是 JSON")
        data = json.loads(match.group(0))
    if not isinstance(data, dict):
        raise ValueError("模型输出 JSON 不是对象")
    return data


def _as_date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None


def _as_decimal(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _as_leave_type(value: Any) -> LeaveType | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if text.upper() in LeaveType.__members__:
        return LeaveType[text.upper()]
    return _LEAVE_ALIASES.get(text)


def _as_period(value: Any) -> DayPeriod | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if text.upper() in DayPeriod.__members__:
        return DayPeriod[text.upper()]
    return _PERIOD_ALIASES.get(text.lower())


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "是"}
    return bool(value)


def _as_list(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, list):
        return [str(item) for item in value if item not in (None, "")]
    return [str(value)]


def normalize_prediction(
    data: dict[str, Any],
    *,
    raw: str = "",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    directory: dict[str, str] | None = None,
    source_text: str | None = None,
) -> Prediction:
    """把模型 JSON 规范化为稳定结构。"""

    directory = directory or {}
    fields_in = data.get("fields") if isinstance(data.get("fields"), dict) else data
    form_raw = str(data.get("form_type", "UNKNOWN")).upper()
    try:
        form_type = FormType(form_raw)
    except ValueError:
        form_type = FormType.UNKNOWN

    handover = fields_in.get("handover_actor_id")
    if isinstance(handover, str) and handover in directory:
        handover = directory[handover]

    fields = {
        "leave_type": _as_leave_type(fields_in.get("leave_type")),
        "start_date": _as_date(fields_in.get("start_date")),
        "end_date": _as_date(fields_in.get("end_date")),
        "start_period": _as_period(fields_in.get("start_period")),
        "end_period": _as_period(fields_in.get("end_period")),
        "duration_days": _as_decimal(fields_in.get("duration_days")),
        "reason": (
            str(fields_in["reason"]).strip() if fields_in.get("reason") else None
        ),
        "handover_actor_id": handover or None,
        "attachment_ids": _as_list(fields_in.get("attachment_ids")),
        "retroactive": _as_bool(fields_in.get("retroactive", False)),
    }
    # 补请是用户原文中的显式信息：模型漏抽时，用原文补齐原因，避免误判“无原因”。
    if (
        fields["retroactive"]
        and not fields["reason"]
        and source_text
        and "补请" in source_text
    ):
        fields["reason"] = "补请"

    return Prediction(
        form_type=form_type,
        fields=fields,
        missing_fields=_as_list(data.get("missing_fields")),
        submittable=_as_bool(data.get("submittable", False)),
        questions=_as_list(data.get("questions")),
        raw=raw,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
    )


class LeaveExtractor:
    """DeepSeek/OpenAI 兼容客户端；仅供 R0 基线与后续生成层使用。"""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        if not self.settings.llm_api_key:
            raise RuntimeError("未配置 LLM_API_KEY，无法运行 R0 基线")
        self.client = OpenAI(
            api_key=self.settings.llm_api_key,
            base_url=self.settings.llm_base_url,
            timeout=self.settings.llm_timeout_seconds,
        )

    def extract(self, case: LeaveCase) -> Prediction:
        prompt = build_prompt(case)
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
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
        except Exception:  # noqa: BLE001 - 某些兼容网关不支持 json_object
            response = self.client.chat.completions.create(
                model=self.settings.llm_model,
                messages=messages,
                temperature=self.settings.llm_temperature,
                max_tokens=800,
            )

        content = response.choices[0].message.content or ""
        data = _extract_json(content)
        usage = response.usage
        return normalize_prediction(
            data,
            raw=content,
            prompt_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            completion_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
            directory=case.context.directory,
            source_text=case.input,
        )
