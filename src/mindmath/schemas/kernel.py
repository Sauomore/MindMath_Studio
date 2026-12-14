"""内核相关请求/响应模型（P2）。

后端只回 ``code`` 与结构化 detail，文案由前端按 ``code`` 查表（§9.5）。
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

__all__ = [
    "CurveRequest",
    "CurveResponse",
    "DomainPoint",
    "InspectRequest",
    "InspectResponse",
]

Kind = Literal["algebraic", "ode", "ode_system", "pde"]


class InspectRequest(BaseModel):
    """解析并分类一个方程（或方程组）。"""

    expression: Annotated[str, Field(min_length=1, max_length=4000)]
    dependent: tuple[str, ...] = ()
    independent: tuple[str, ...] = ()
    parameters: tuple[str, ...] = ()
    derived: dict[str, str] | None = None


class InspectResponse(BaseModel):
    kind: Kind
    dependent: tuple[str, ...]
    independent: tuple[str, ...]
    parameters: tuple[str, ...]
    order: int
    linear: bool
    autonomous: bool
    latex: str
    nodes: int
    warnings: tuple[str, ...] = ()


class CurveRequest(BaseModel):
    """把 ``y = f(x)`` 在区间上算成数据点。"""

    expression: Annotated[str, Field(min_length=1, max_length=4000)]
    x_min: float = -5.0
    x_max: float = 5.0
    steps: Annotated[int, Field(ge=2, le=20_000)] = 200
    params: dict[str, float] = Field(default_factory=dict)
    dependent: tuple[str, ...] = ("y",)
    independent: tuple[str, ...] = ("x",)
    derived: dict[str, str] | None = None


class DomainPoint(BaseModel):
    """一个无定义的点，附带原因——绝不只是 ``nan``。"""

    position: int
    reason: Literal["log_domain", "sqrt_domain", "div_zero"]
    expression: str


class CurveResponse(BaseModel):
    x: tuple[float, ...]
    y: tuple[float, ...]
    latex: str
    kind: str
    warnings: tuple[str, ...] = ()
    domain_issues: tuple[DomainPoint, ...] = ()
