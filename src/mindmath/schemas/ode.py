"""ODE 求解的请求/响应模型（P3）。"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

__all__ = ["OdeSolveRequest", "OdeSolveResponse"]

Method = Literal["auto", "RK45", "RK23", "DOP853", "Radau", "BDF", "LSODA"]


class OdeSolveRequest(BaseModel):
    """一次初值问题。``params`` 的键同时也是参数声明。"""

    expression: Annotated[str, Field(min_length=1, max_length=4000)]
    t_span: tuple[float, float]
    #: 初值向量，元素个数必须等于方程的一阶化维数（阶数 / 方程组规模）。
    y0: Annotated[tuple[float, ...], Field(min_length=1, max_length=64)]
    params: dict[str, float] = Field(default_factory=dict)
    points: Annotated[int, Field(ge=2, le=20_000)] = 400
    method: Method = "auto"
    rtol: Annotated[float, Field(gt=0, le=0.1)] = 1.0e-6
    atol: Annotated[float, Field(gt=0, le=1.0)] = 1.0e-9
    dependent: tuple[str, ...] = ()
    independent: tuple[str, ...] = ()


class OdeSolveResponse(BaseModel):
    independent: str
    t: tuple[float, ...]
    #: 按分量名索引的时间序列，直接可喂给绘图组件。
    series: dict[str, tuple[float, ...]]
    labels: tuple[str, ...]
    order: int
    method: str
    stiff: bool
    stiffness_ratio: float
    warnings: tuple[str, ...] = ()
    diagnostics: dict[str, float | int | str] = Field(default_factory=dict)
