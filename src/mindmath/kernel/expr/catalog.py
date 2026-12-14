"""预设方程目录的加载与校验。

旧版把 31 条预设写在 ``utils.py`` 的裸字典里（无类型、无校验、无类型元数据），
因此「预设自身就被分发到错误分支」这类问题无法被测试发现。

新版把它资源化为 ``catalog.json``，并在此做**结构校验**：
id 唯一、表达式非空、类型取值合法、参数与自变量不冲突。
校验失败直接抛错——宁可启动失败，也不要带着坏数据运行。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from mindmath.kernel.errors import UnsupportedEquationError

__all__ = ["PresetCatalog", "PresetEquation", "load_catalog"]

Category = Literal["algebraic", "ode", "ode_system", "pde"]
_CATEGORIES: frozenset[str] = frozenset({"algebraic", "ode", "ode_system", "pde"})

_CATALOG_PATH = Path(__file__).with_name("catalog.json")


@dataclass(frozen=True, slots=True)
class PresetEquation:
    """一条预设方程的不可变描述。"""

    id: str
    name_zh: str
    name_en: str
    category: str
    expression: str
    display: str
    params: tuple[str, ...]
    independent: tuple[str, ...]
    dependent: tuple[str, ...]
    description_zh: str
    description_en: str
    expected_kind: str
    has_golden: bool
    # 派生量：在表达式里被引用、但由其它符号组合出来的中间量。
    # 典型例子是布莱克-舒尔斯的 d1/d2。以有序元组表示，保持不可变。
    derived: tuple[tuple[str, str], ...] = ()

    @property
    def derived_dict(self) -> dict[str, str]:
        return dict(self.derived)


@dataclass(frozen=True, slots=True)
class PresetCatalog:
    """全部预设方程，附带按 id 与按类别的索引。"""

    schema_version: int
    entries: tuple[PresetEquation, ...]

    def __len__(self) -> int:
        return len(self.entries)

    def by_id(self, key: str) -> PresetEquation:
        for entry in self.entries:
            if entry.id == key:
                return entry
        raise UnsupportedEquationError(f"未知的预设方程 id: {key!r}", detail={"id": key})

    def by_category(self, category: str) -> tuple[PresetEquation, ...]:
        return tuple(e for e in self.entries if e.category == category)

    def categories(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for entry in self.entries:
            counts[entry.category] = counts.get(entry.category, 0) + 1
        return counts


def _require_list(raw: dict[str, Any], key: str, entry_id: str) -> tuple[str, ...]:
    value = raw.get(key)
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise UnsupportedEquationError(
            "预设方程字段格式错误：应为字符串数组",
            detail={"id": entry_id, "field": key, "got": type(value).__name__},
        )
    return tuple(value)


def _require_derived(raw: dict[str, Any], entry_id: str) -> tuple[tuple[str, str], ...]:
    value = raw.get("derived")
    if value is None:
        return ()
    if not isinstance(value, dict) or not all(
        isinstance(key, str) and isinstance(item, str) for key, item in value.items()
    ):
        raise UnsupportedEquationError(
            "预设方程字段格式错误：derived 应为「名字 → 表达式」的对象",
            detail={"id": entry_id, "field": "derived"},
        )
    return tuple((key, item) for key, item in value.items())


def _parse_entry(raw: dict[str, Any]) -> PresetEquation:
    entry_id = str(raw.get("id", "")).strip()
    if not entry_id:
        raise UnsupportedEquationError("预设方程缺少 id", detail={"raw_keys": sorted(raw)})

    expression = str(raw.get("expression", "")).strip()
    if not expression:
        raise UnsupportedEquationError("预设方程缺少表达式", detail={"id": entry_id})

    category = str(raw.get("category", "")).strip()
    if category not in _CATEGORIES:
        raise UnsupportedEquationError(
            "预设方程的类别不合法",
            detail={"id": entry_id, "category": category, "allowed": sorted(_CATEGORIES)},
        )

    params = _require_list(raw, "params", entry_id)
    independent = _require_list(raw, "independent", entry_id)
    dependent = _require_list(raw, "dependent", entry_id)

    clash = set(params) & set(independent)
    if clash:
        raise UnsupportedEquationError(
            "参数与自变量重名",
            detail={"id": entry_id, "clash": sorted(clash)},
            hint="同一符号不能既是待拟合参数又是自变量，否则参数绑定无法确定。",
        )

    return PresetEquation(
        id=entry_id,
        name_zh=str(raw.get("name_zh", entry_id)),
        name_en=str(raw.get("name_en", entry_id)),
        category=category,
        expression=expression,
        display=str(raw.get("display", expression)),
        params=params,
        independent=independent,
        dependent=dependent,
        description_zh=str(raw.get("description_zh", "")),
        description_en=str(raw.get("description_en", "")),
        expected_kind=str(raw.get("expected_kind", category)),
        has_golden=bool(raw.get("has_golden", False)),
        derived=_require_derived(raw, entry_id),
    )


def load_catalog(path: Path | None = None) -> PresetCatalog:
    """读取并校验预设方程目录。任何结构问题都会抛 :class:`UnsupportedEquationError`。"""
    target = path or _CATALOG_PATH
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise UnsupportedEquationError("预设方程目录缺失", detail={"path": str(target)}) from exc
    except json.JSONDecodeError as exc:
        raise UnsupportedEquationError(
            "预设方程目录不是合法 JSON",
            detail={"path": str(target), "error": str(exc)},
        ) from exc

    if not isinstance(payload, dict):
        raise UnsupportedEquationError("预设方程目录根节点必须是对象")

    raw_entries = payload.get("entries")
    if not isinstance(raw_entries, list):
        raise UnsupportedEquationError("预设方程目录缺少 entries 数组")

    entries = tuple(_parse_entry(raw) for raw in raw_entries if isinstance(raw, dict))

    seen: set[str] = set()
    for entry in entries:
        if entry.id in seen:
            raise UnsupportedEquationError("预设方程 id 重复", detail={"id": entry.id})
        seen.add(entry.id)

    return PresetCatalog(
        schema_version=int(payload.get("schema_version", 1)),
        entries=entries,
    )
