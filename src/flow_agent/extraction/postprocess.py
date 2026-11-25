"""R3 配置层：显式天数/日期归一化与证据纠正。

只做确定性的原文解析，不引入新的模型调用：
- 原文写了“N 天/三天/半天”时，以原文为准；
- 有开始日期和总天数时，按工作日历推结束日期；
- 原文没有“补”却标记补请时，纠正为否。
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from flow_agent.domain.common.enums import SecurityLevel, Urgency
from flow_agent.domain.leave.schema import WorkCalendar
from flow_agent.eval.dataset import LeaveCase, MatterCase
from flow_agent.extraction.leave import Prediction

_CN_DIGITS = {
    "零": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
_ARABIC_DAYS = re.compile(r"(\d+(?:\.\d+)?)\s*天")
_CHINESE_DAYS = re.compile(r"([一二两三四五六七八九十]+)\s*天")
_TITLE_WRITE = re.compile(r"标题(?:就)?写[“\"'‘]?([^，,。”\"'’]+)")


def parse_chinese_number(text: str) -> int | None:
    if not text:
        return None
    if text == "十":
        return 10
    if "十" in text:
        left, _, right = text.partition("十")
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    return _CN_DIGITS.get(text)


def explicit_duration(text: str) -> Decimal | None:
    """只解析“天”，不解析“日”，避免把 12 月 2 日当成 2 天。"""

    if "半天" in text:
        return Decimal("0.5")
    match = _ARABIC_DAYS.search(text)
    if match:
        return Decimal(match.group(1))
    match = _CHINESE_DAYS.search(text)
    if match:
        value = parse_chinese_number(match.group(1))
        if value:
            return Decimal(value)
    return None


def end_date_for_workdays(
    calendar: WorkCalendar, start: date, days: Decimal
) -> date | None:
    if days <= 0:
        return start
    if days == Decimal("0.5"):
        return start
    if days != days.to_integral_value():
        return None
    remaining = int(days)
    current = start
    counted = 0
    while True:
        if calendar.is_workday(current):
            counted += 1
            if counted == remaining:
                return current
        current += timedelta(days=1)


def postprocess_prediction(prediction: Prediction, case: LeaveCase) -> Prediction:
    """在进入约束层之前做原文归一化。"""

    fields = dict(prediction.fields)
    text = case.input
    calendar = case.context.calendar
    start = fields.get("start_date")
    end = fields.get("end_date")

    explicit = explicit_duration(text)
    if explicit is not None:
        if start is not None and not calendar.is_workday(start) and end is not None:
            # 开始日不是工作日时，按实际工作日重算，不能直接相信“N 天”。
            fields["duration_days"] = calendar.expected_duration(
                start, end, fields.get("start_period"), fields.get("end_period")
            )
        else:
            fields["duration_days"] = explicit
            if start is not None and calendar.is_workday(start):
                end_from_duration = end_date_for_workdays(calendar, start, explicit)
                if end_from_duration is not None:
                    fields["end_date"] = end_from_duration
    elif start is not None and end is not None:
        if start > end:
            fields["duration_days"] = Decimal("0")
        elif (
            fields.get("duration_days") != Decimal("0.5")
            and fields.get("start_period") is not None
            and fields.get("end_period") is not None
        ):
            fields["duration_days"] = calendar.expected_duration(
                start, end, fields.get("start_period"), fields.get("end_period")
            )

    if "补请" in text:
        fields["retroactive"] = True
    elif fields.get("retroactive") and "补" not in text:
        fields["retroactive"] = False

    return replace(prediction, fields=fields)


def postprocess_matter(prediction: Prediction, case: MatterCase) -> Prediction:
    """R3 公文归一化：显式标题、紧急程度、密级以原文为准。"""

    fields = dict(prediction.fields)
    text = case.input
    title_match = _TITLE_WRITE.search(text)
    if title_match:
        fields["title"] = title_match.group(1).strip()
    if "特急" in text:
        fields["urgency"] = Urgency.EMERGENCY
    elif "紧急" in text:
        fields["urgency"] = Urgency.URGENT
    if "秘密" in text or "机密" in text:
        fields["security_level"] = SecurityLevel.SECRET
    elif "公开" in text:
        fields["security_level"] = SecurityLevel.PUBLIC
    return replace(prediction, fields=fields)
