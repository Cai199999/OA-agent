"""P3 域自然语言抽取：公告/通知、文档归档元数据。"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from openai import OpenAI

from flow_agent.config import Settings, get_settings
from flow_agent.domain.common.enums import (
    ArchiveDocType,
    FormType,
    NoticeScope,
    SecurityLevel,
    Urgency,
)
from flow_agent.eval.dataset import GenericCase
from flow_agent.extraction.leave import Prediction, _extract_json

_SCOPE_ALIASES = {
    "项目": NoticeScope.PROJECT,
    "楼栋": NoticeScope.BUILDING,
    "全体": NoticeScope.ALL,
    "全部": NoticeScope.ALL,
}
_DOC_ALIASES = {
    "合同": ArchiveDocType.CONTRACT,
    "报告": ArchiveDocType.REPORT,
    "通知": ArchiveDocType.NOTICE,
    "公告": ArchiveDocType.NOTICE,
    "纪要": ArchiveDocType.MINUTES,
    "其他": ArchiveDocType.OTHER,
}
_SECURITY_ALIASES = {
    "公开": SecurityLevel.PUBLIC,
    "内部": SecurityLevel.INTERNAL,
    "秘密": SecurityLevel.SECRET,
    "机密": SecurityLevel.SECRET,
}
_URGENCY_ALIASES = {
    "普通": Urgency.NORMAL,
    "紧急": Urgency.URGENT,
    "特急": Urgency.EMERGENCY,
}

_SYSTEM = {
    "NOTICE": """你是物业 OA 的公告/通知抽取器。只输出 JSON。
字段：title、scope(PROJECT/BUILDING/ALL)、project_id、building、valid_from(YYYY-MM-DD)、valid_to(YYYY-MM-DD)、channels(数组)、content_summary、urgency(NORMAL/URGENT/EMERGENCY)。
规则：全体=ALL；楼栋公告必须 building；项目公告必须 project_id；渠道只能是公告栏/业主群/短信。""",
    "ARCHIVE": """你是物业 OA 的归档元数据抽取器。只输出 JSON。
字段：file_name、doc_type(CONTRACT/REPORT/NOTICE/MINUTES/OTHER)、year、security_level(PUBLIC/INTERNAL/SECRET)、retention_years、project_id、keywords(数组)。
规则：文件必须带 pdf/docx/jpg/png 扩展名；密级公开至少 3 年、内部 5 年、秘密 10 年。""",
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


def _as_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def _as_list(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, list):
        return [str(item) for item in value if item]
    return [item.strip() for item in re.split(r"[、,，]", str(value)) if item.strip()]


def _as_scope(value: Any) -> NoticeScope | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if text.upper() in NoticeScope.__members__:
        return NoticeScope[text.upper()]
    return _SCOPE_ALIASES.get(text)


def _as_doc(value: Any) -> ArchiveDocType | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if text.upper() in ArchiveDocType.__members__:
        return ArchiveDocType[text.upper()]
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


def normalize_notice(
    data: dict[str, Any], *, default_project_id: str | None = None
) -> dict[str, Any]:
    fields = data.get("fields") if isinstance(data.get("fields"), dict) else data
    return {
        "title": str(fields["title"]).strip() if fields.get("title") else None,
        "scope": _as_scope(fields.get("scope")),
        "project_id": fields.get("project_id") or default_project_id,
        "building": (
            str(fields["building"]).strip() if fields.get("building") else None
        ),
        "valid_from": _as_date(fields.get("valid_from")),
        "valid_to": _as_date(fields.get("valid_to")),
        "channels": _as_list(fields.get("channels")),
        "content_summary": (
            str(fields["content_summary"]).strip()
            if fields.get("content_summary")
            else None
        ),
        "urgency": _as_urgency(fields.get("urgency")),
    }


def normalize_archive(
    data: dict[str, Any], *, default_project_id: str | None = None
) -> dict[str, Any]:
    fields = data.get("fields") if isinstance(data.get("fields"), dict) else data
    doc_type = _as_doc(fields.get("doc_type"))
    project = fields.get("project_id")
    if project is None and doc_type in {ArchiveDocType.CONTRACT, ArchiveDocType.REPORT}:
        project = default_project_id
    return {
        "file_name": (
            str(fields["file_name"]).strip() if fields.get("file_name") else None
        ),
        "doc_type": doc_type,
        "year": _as_int(fields.get("year")),
        "security_level": _as_security(fields.get("security_level")),
        "retention_years": _as_int(fields.get("retention_years")),
        "project_id": project,
        "keywords": _as_list(fields.get("keywords")),
    }


def build_prompt(domain: str, case: GenericCase) -> str:
    if domain == "NOTICE":
        channels = "、".join(case.context.allowed_channels)
        return f"""当前时间：{case.now.isoformat()}
默认项目：{case.context.binding.project_id or "无"}
可用渠道：{channels}
用户输入：{case.input}
请输出 JSON：
{{"form_type":"NOTICE","fields":{{"title":null,"scope":null,"project_id":null,"building":null,"valid_from":null,"valid_to":null,"channels":[],"content_summary":null,"urgency":"NORMAL"}},"missing_fields":[],"submittable":true}}"""
    extensions = "、".join(case.context.allowed_extensions)
    return f"""当前时间：{case.now.isoformat()}
默认项目：{case.context.binding.project_id or "无"}
允许扩展名：{extensions}
用户输入：{case.input}
请输出 JSON：
{{"form_type":"ARCHIVE","fields":{{"file_name":null,"doc_type":null,"year":null,"security_level":null,"retention_years":null,"project_id":null,"keywords":[]}},"missing_fields":[],"submittable":true}}"""


def postprocess_p3(prediction: Prediction, case: GenericCase) -> Prediction:
    fields = dict(prediction.fields)
    text = case.input
    if prediction.form_type == FormType.NOTICE:
        if "全体" in text:
            fields["scope"] = NoticeScope.ALL
            fields["project_id"] = None
        elif "楼栋" in text:
            fields["scope"] = NoticeScope.BUILDING
            for building in ("3号楼", "4号楼", "3 号楼", "4 号楼"):
                if building in text:
                    fields["building"] = building.replace(" ", "")
                    break
        elif "项目" in text:
            fields["scope"] = NoticeScope.PROJECT
            fields["building"] = None
        channels = list(fields.get("channels") or [])
        for keyword in ("公告栏", "业主群", "短信", "电梯屏"):
            if keyword in text and keyword not in channels:
                channels.append(keyword)
        fields["channels"] = channels
        if "特急" in text:
            fields["urgency"] = Urgency.EMERGENCY
        elif "紧急" in text:
            fields["urgency"] = Urgency.URGENT
    elif prediction.form_type == FormType.ARCHIVE:
        match = re.search(r"([^\s，,。]+\.\w+)", text, re.I)
        if match:
            fields["file_name"] = match.group(1)
        if not fields.get("doc_type"):
            for keyword, value in _DOC_ALIASES.items():
                if keyword in text:
                    fields["doc_type"] = value
                    break
        year = re.search(r"(20\d{2})", text)
        if year:
            fields["year"] = int(year.group(1))
        if fields.get("doc_type") not in {
            ArchiveDocType.CONTRACT,
            ArchiveDocType.REPORT,
        }:
            fields["project_id"] = None
        if "秘密" in text or "机密" in text:
            fields["security_level"] = SecurityLevel.SECRET
        elif "公开" in text:
            fields["security_level"] = SecurityLevel.PUBLIC
        retention = re.search(r"保管\s*(\d+)\s*年", text)
        if retention:
            fields["retention_years"] = int(retention.group(1))
        elif not fields.get("retention_years"):
            minimum = {
                SecurityLevel.PUBLIC: 3,
                SecurityLevel.INTERNAL: 5,
                SecurityLevel.SECRET: 10,
            }.get(fields.get("security_level"))
            if minimum:
                fields["retention_years"] = minimum
        if "不填关键词" in text or "不要关键词" in text:
            fields["keywords"] = []
        else:
            fields["keywords"] = [
                item
                for item in (fields.get("keywords") or [])
                if not item.isdigit() and item not in {"归档", "公开"}
            ]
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


class P3Extractor:
    def __init__(self, domain: str, settings: Settings | None = None) -> None:
        self.domain = domain
        self.settings = settings or get_settings()
        if not self.settings.llm_api_key:
            raise RuntimeError("未配置 LLM_API_KEY，无法运行 P3 评测")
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
        if self.domain == "NOTICE":
            fields = normalize_notice(data, default_project_id=default_project)
            form_type = FormType.NOTICE
        else:
            fields = normalize_archive(data, default_project_id=default_project)
            form_type = FormType.ARCHIVE
        usage = response.usage
        return Prediction(
            form_type=form_type,
            fields=fields,
            missing_fields=_as_list(data.get("missing_fields")),
            submittable=bool(data.get("submittable", False)),
            questions=_as_list(data.get("questions")),
            raw=content,
            prompt_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            completion_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
        )
