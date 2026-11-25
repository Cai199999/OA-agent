"""公文要素抽取（R0 基线）。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from openai import OpenAI

from flow_agent.config import Settings, get_settings
from flow_agent.domain.common.enums import DocType, FormType, SecurityLevel, Urgency
from flow_agent.eval.dataset import MatterCase
from flow_agent.extraction.leave import Prediction, _extract_json

_DOC_ALIASES = {
    "通知": DocType.NOTICE,
    "公告": DocType.NOTICE,
    "请示": DocType.REQUEST,
    "报告": DocType.REPORT,
    "汇报": DocType.REPORT,
    "函": DocType.LETTER,
    "公函": DocType.LETTER,
    "纪要": DocType.MINUTES,
    "会议纪要": DocType.MINUTES,
    "意见": DocType.OPINION,
}

_SECURITY_ALIASES = {
    "公开": SecurityLevel.PUBLIC,
    "内部": SecurityLevel.INTERNAL,
    "秘密": SecurityLevel.SECRET,
    "机密": SecurityLevel.SECRET,
}

_URGENCY_ALIASES = {
    "普通": Urgency.NORMAL,
    "一般": Urgency.NORMAL,
    "紧急": Urgency.URGENT,
    "加急": Urgency.URGENT,
    "特急": Urgency.EMERGENCY,
}

SYSTEM_PROMPT = """你是物业 OA 的公文要素抽取器。只输出 JSON，不要输出解释或 Markdown。

请把用户输入抽取成公文要素。字段：
- form_type: MATTER
- fields:
  - doc_type: NOTICE/REQUEST/REPORT/LETTER/MINUTES/OPINION
  - title: 公文标题（应包含事由和文种）
  - addressee: 主送单位数组
  - cc: 抄送单位数组
  - security_level: PUBLIC/INTERNAL/SECRET
  - urgency: NORMAL/URGENT/EMERGENCY
  - project_id: 物业项目编号或 null
  - reason: 特急原因或 null
  - doc_number: 已有文号或 null
- missing_fields: 缺少的字段名数组
- submittable: 仅表示信息是否齐全；不要判断密级权限、审批链
- questions: 需要追问的问题

约束：
1. 请示只能有 1 个主送；通知/报告/函/纪要/意见可有多个主送。
2. 主送/抄送不得重复；抄送不得与主送重复。
3. 特急件必须有 reason。
4. 不得编造单位；主送/抄送优先使用单位目录。
5. 信息不全时写入 missing_fields，并把 submittable 设为 false。
"""


def build_prompt(case: MatterCase) -> str:
    ctx = case.context
    directory = (
        "、".join(f"{name}={actor}" for name, actor in ctx.directory.items()) or "无"
    )
    return f"""当前时间：{case.now.isoformat()}
时区：{case.timezone}
员工：{ctx.binding.employee_no}，部门：{ctx.binding.dept_id}，项目：{ctx.binding.project_id or "未分配"}
本人密级权限：{ctx.binding.clearance.value}
可用单位目录：{directory}

用户输入：{case.input}

请输出 JSON：
{{
  "form_type": "MATTER",
  "fields": {{
    "doc_type": "NOTICE",
    "title": "关于……的通知",
    "addressee": [],
    "cc": [],
    "security_level": "INTERNAL",
    "urgency": "NORMAL",
    "project_id": null,
    "reason": null,
    "doc_number": null
  }},
  "missing_fields": [],
  "submittable": true,
  "questions": []
}}"""


def _as_doc_type(value: Any) -> DocType | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if text.upper() in DocType.__members__:
        return DocType[text.upper()]
    return _DOC_ALIASES.get(text)


def _as_security(value: Any) -> SecurityLevel | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if text.upper() in SecurityLevel.__members__:
        return SecurityLevel[text.upper()]
    return _SECURITY_ALIASES.get(text)


def _as_urgency(value: Any) -> Urgency:
    if value in (None, ""):
        return Urgency.NORMAL
    text = str(value).strip()
    if text.upper() in Urgency.__members__:
        return Urgency[text.upper()]
    return _URGENCY_ALIASES.get(text, Urgency.NORMAL)


def _as_recipients(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [item.strip() for item in re.split(r"[、,，]", str(value)) if item.strip()]


def normalize_matter(
    data: dict[str, Any],
    *,
    raw: str = "",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    default_project_id: str | None = None,
) -> Prediction:
    fields_in = data.get("fields") if isinstance(data.get("fields"), dict) else data
    fields = {
        "doc_type": _as_doc_type(fields_in.get("doc_type")),
        "title": (str(fields_in["title"]).strip() if fields_in.get("title") else None),
        "addressee": _as_recipients(fields_in.get("addressee")),
        "cc": _as_recipients(fields_in.get("cc")),
        "security_level": _as_security(fields_in.get("security_level")),
        "urgency": _as_urgency(fields_in.get("urgency")),
        "project_id": fields_in.get("project_id") or default_project_id,
        "reason": (
            str(fields_in["reason"]).strip() if fields_in.get("reason") else None
        ),
        "doc_number": (
            str(fields_in["doc_number"]).strip()
            if fields_in.get("doc_number")
            else None
        ),
    }
    return Prediction(
        form_type=FormType.MATTER,
        fields=fields,
        missing_fields=_as_recipients(data.get("missing_fields")),
        submittable=bool(data.get("submittable", False)),
        questions=_as_recipients(data.get("questions")),
        raw=raw,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
    )


@dataclass
class MatterExtractor:
    settings: Settings | None = None

    def __post_init__(self) -> None:
        self.settings = self.settings or get_settings()
        if not self.settings.llm_api_key:
            raise RuntimeError("未配置 LLM_API_KEY，无法运行公文评测")
        self.client = OpenAI(
            api_key=self.settings.llm_api_key,
            base_url=self.settings.llm_base_url,
            timeout=self.settings.llm_timeout_seconds,
        )

    def extract(self, case: MatterCase) -> Prediction:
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
        except Exception:  # noqa: BLE001
            response = self.client.chat.completions.create(
                model=self.settings.llm_model,
                messages=messages,
                temperature=self.settings.llm_temperature,
                max_tokens=800,
            )
        content = response.choices[0].message.content or ""
        data = _extract_json(content)
        usage = response.usage
        return normalize_matter(
            data,
            raw=content,
            prompt_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            completion_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
            default_project_id=case.context.binding.project_id,
        )
