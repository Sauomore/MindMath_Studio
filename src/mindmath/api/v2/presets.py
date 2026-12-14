"""预设方程目录端点（P6）。

前端需要「不改一个字就能列出全部预设」，因此这里除了原样的描述文字，
还直接给出服务端算好的 LaTeX——避免让浏览器再解析一遍数学表达式。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter

from mindmath.kernel.expr.catalog import PresetEquation, load_catalog
from mindmath.kernel.expr.ir import build_ir
from mindmath.kernel.expr.parser import parse_equation
from mindmath.schemas.preset import PresetOut

logger = logging.getLogger(__name__)

router = APIRouter(tags=["presets"])


def _latex_for(entry: PresetEquation) -> str:
    """预先算好 LaTeX；算不出来就留空，不能因此让整个列表 500。"""
    try:
        parsed = parse_equation(
            entry.expression,
            dependent=entry.dependent,
            independent=entry.independent,
            parameters=entry.params,
            derived=entry.derived_dict or None,
        )
        return build_ir(parsed, raw=entry.expression).latex
    except Exception:
        logger.debug("预设 %s 的 LaTeX 生成失败", entry.id, exc_info=True)
        return ""


@router.get("/presets", response_model=list[PresetOut])
def list_presets() -> list[PresetOut]:
    """列出全部预设方程。

    中英文描述都返回，语言切换在客户端完成，不需要重新请求。
    """
    return [
        PresetOut(
            id=entry.id,
            name_zh=entry.name_zh,
            name_en=entry.name_en,
            category=entry.category,
            expression=entry.expression,
            display=entry.display,
            params=entry.params,
            independent=entry.independent,
            dependent=entry.dependent,
            description_zh=entry.description_zh,
            description_en=entry.description_en,
            expected_kind=entry.expected_kind,
            has_golden=entry.has_golden,
            latex=_latex_for(entry),
        )
        for entry in load_catalog().entries
    ]
