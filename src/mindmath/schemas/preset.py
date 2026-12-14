"""预设方程目录的对外模型（P6）。

描述文字允许包含 Markdown 与 ``$...$`` 行内公式——渲染在前端完成，
后端只负责原样返回，不掺任何展示逻辑。
"""

from __future__ import annotations

from pydantic import BaseModel

__all__ = ["PresetOut"]


class PresetOut(BaseModel):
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
    #: 服务端算好的 LaTeX，前端直接交给 KaTeX。
    latex: str = ""
