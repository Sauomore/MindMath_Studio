"""一维抛物型 PDE 求解的请求/响应模型（P3）。"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, Field

__all__ = ["PdeSolveRequest", "PdeSolveResponse"]


class PdeSolveRequest(BaseModel):
    """``du/dt = R(u, u_x, u_xx, x, t)`` 的一次求解。"""

    expression: Annotated[str, Field(min_length=1, max_length=4000)]
    x_span: tuple[float, float]
    t_span: tuple[float, float]
    #: 初值条件表达式，可写成 ``u = sin(pi*x)`` 或直接 ``sin(pi*x)``。
    initial: Annotated[str, Field(min_length=1, max_length=2000)]
    nx: Annotated[int, Field(ge=8, le=4000)] = 101
    #: 省略时按 CFL 条件自动选择，保证稳定。
    dt: Annotated[float, Field(gt=0)] | None = None
    params: dict[str, float] = Field(default_factory=dict)
    #: 左右边界值（齐次 Dirichlet 时填 [0, 0]）。
    boundary: tuple[float, float] = (0.0, 0.0)
    #: 返回的时间快照数。原始步数可能上万，全返回会把响应撑爆。
    snapshots: Annotated[int, Field(ge=2, le=500)] = 21


class PdeSolveResponse(BaseModel):
    x: tuple[float, ...]
    t: tuple[float, ...]
    #: ``u[step][i]``：第 step 个快照、第 i 个空间格点。
    u: tuple[tuple[float, ...], ...]
    nx: int
    nt: int
    dx: float
    dt: float
    method: str
    cfl: dict[str, float]
    warnings: tuple[str, ...] = ()
