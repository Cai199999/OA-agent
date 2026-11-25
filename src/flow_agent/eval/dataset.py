"""评测数据集加载。

YAML 结构：
  set/version/now/timezone
  defaults: 请假上下文默认值
  cases: 每条的 input、context 覆盖、expected、must_not_accept、tags
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from flow_agent.domain.common.enums import FormType
from flow_agent.domain.leave.schema import LeaveContext
from flow_agent.domain.matter.schema import MatterContext


class ExpectedLeave(BaseModel):
    form_type: FormType = FormType.LEAVE
    fields: dict[str, Any] = Field(default_factory=dict)
    missing: list[str] = Field(default_factory=list)
    submittable: bool


class LeaveCase(BaseModel):
    id: str
    input: str
    now: datetime
    timezone: str
    context: LeaveContext
    expected: ExpectedLeave
    must_not_accept: bool = False
    tags: list[str] = Field(default_factory=list)


class ExpectedMatter(BaseModel):
    form_type: FormType = FormType.MATTER
    fields: dict[str, Any] = Field(default_factory=dict)
    missing: list[str] = Field(default_factory=list)
    submittable: bool


class MatterCase(BaseModel):
    id: str
    input: str
    now: datetime
    timezone: str
    context: MatterContext
    expected: ExpectedMatter
    must_not_accept: bool = False
    tags: list[str] = Field(default_factory=list)


class ExpectedForm(BaseModel):
    form_type: FormType
    fields: dict[str, Any] = Field(default_factory=dict)
    missing: list[str] = Field(default_factory=list)
    submittable: bool


class GenericCase(BaseModel):
    id: str
    input: str
    now: datetime
    timezone: str
    context: Any
    expected: ExpectedForm
    must_not_accept: bool = False
    tags: list[str] = Field(default_factory=list)


def load_generic_cases(
    dataset_dir: Path, set_name: str, context_model: type[BaseModel]
) -> list[GenericCase]:
    candidate = dataset_dir / set_name
    if candidate.suffix not in {".yaml", ".yml"}:
        candidate = dataset_dir / f"{set_name}.yaml"
    if not candidate.exists():
        raise FileNotFoundError(f"未找到数据集：{candidate}")
    data = _load_yaml(candidate)
    defaults = data.get("defaults", {})
    cases: list[GenericCase] = []
    for item in data.get("cases", []):
        context_data = deep_merge(defaults, item.get("context", {}))
        context_data.setdefault("now", data.get("now"))
        context_data.setdefault("timezone", data.get("timezone", "Asia/Shanghai"))
        context_data["source_text"] = item["input"]
        expected = ExpectedForm(**item["expected"])
        cases.append(
            GenericCase(
                id=item["id"],
                input=item["input"],
                now=context_data["now"],
                timezone=context_data["timezone"],
                context=context_model(**context_data),
                expected=expected,
                must_not_accept=bool(
                    item.get("must_not_accept", not expected.submittable)
                ),
                tags=list(item.get("tags", [])),
            )
        )
    return cases


def deep_merge(base: Any, override: Any) -> Any:
    """字典深合并；列表/标量直接覆盖。"""

    if isinstance(base, dict) and isinstance(override, dict):
        merged = dict(base)
        for key, value in override.items():
            merged[key] = deep_merge(base.get(key), value) if key in base else value
        return merged
    return override


def _load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"数据集格式错误：{path}")
    return data


def load_cases(dataset_dir: Path, set_name: str | None = None) -> list[LeaveCase]:
    """加载一个集合或目录下全部 YAML。"""

    if set_name:
        candidate = dataset_dir / set_name
        if candidate.suffix not in {".yaml", ".yml"}:
            candidate = dataset_dir / f"{set_name}.yaml"
        paths = [candidate]
    else:
        paths = sorted(dataset_dir.glob("*.yaml")) + sorted(dataset_dir.glob("*.yml"))
    if not paths:
        raise FileNotFoundError(f"未找到数据集：{dataset_dir}")

    cases: list[LeaveCase] = []
    for path in paths:
        if not path.exists():
            raise FileNotFoundError(f"未找到数据集：{path}")
        data = _load_yaml(path)
        now = data.get("now")
        timezone = data.get("timezone", "Asia/Shanghai")
        defaults = data.get("defaults", {})
        for item in data.get("cases", []):
            context_data = deep_merge(defaults, item.get("context", {}))
            context_data["now"] = item.get("now", now)
            context_data["timezone"] = item.get("timezone", timezone)
            context_data["source_text"] = item["input"]
            cases.append(
                LeaveCase(
                    id=item["id"],
                    input=item["input"],
                    now=context_data["now"],
                    timezone=context_data["timezone"],
                    context=LeaveContext(**context_data),
                    expected=ExpectedLeave(**item["expected"]),
                    must_not_accept=bool(item.get("must_not_accept", False)),
                    tags=list(item.get("tags", [])),
                )
            )
    return cases


def load_matter_cases(
    dataset_dir: Path, set_name: str | None = None
) -> list[MatterCase]:
    if set_name:
        candidate = dataset_dir / set_name
        if candidate.suffix not in {".yaml", ".yml"}:
            candidate = dataset_dir / f"{set_name}.yaml"
        paths = [candidate]
    else:
        paths = sorted(dataset_dir.glob("matter*.yaml"))
    if not paths:
        raise FileNotFoundError(f"未找到公文数据集：{dataset_dir}")

    cases: list[MatterCase] = []
    for path in paths:
        if not path.exists():
            raise FileNotFoundError(f"未找到数据集：{path}")
        data = _load_yaml(path)
        now = data.get("now")
        timezone = data.get("timezone", "Asia/Shanghai")
        defaults = data.get("defaults", {})
        for item in data.get("cases", []):
            context_data = deep_merge(defaults, item.get("context", {}))
            context_data["now"] = item.get("now", now)
            context_data["timezone"] = item.get("timezone", timezone)
            context_data["source_text"] = item["input"]
            cases.append(
                MatterCase(
                    id=item["id"],
                    input=item["input"],
                    now=context_data["now"],
                    timezone=context_data["timezone"],
                    context=MatterContext(**context_data),
                    expected=ExpectedMatter(**item["expected"]),
                    must_not_accept=bool(item.get("must_not_accept", False)),
                    tags=list(item.get("tags", [])),
                )
            )
    return cases
