"""拟合的请求/响应模型（P4）。"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, Field

__all__ = ["FitRequestModel", "FitResponse", "ParameterOut"]


class FitRequestModel(BaseModel):
    """对 ``y = f(x)`` 做最小二乘拟合。"""

    model: Annotated[str, Field(min_length=1, max_length=4000)]
    x: Annotated[list[float], Field(min_length=3, max_length=200_000)]
    y: Annotated[list[float], Field(min_length=3, max_length=200_000)]
    #: 省略时从模型文本自动推断；显式给出可固定顺序。
    params: tuple[str, ...] = ()
    p0: dict[str, float] = Field(default_factory=dict)
    #: 参数边界，``{"a": [0, 1]}``；``null`` 表示该侧无界。
    bounds: dict[str, tuple[float | None, float | None]] = Field(default_factory=dict)
    sigma: list[float] | None = None
    dependent: tuple[str, ...] = ("y",)
    independent: tuple[str, ...] = ("x",)


class ParameterOut(BaseModel):
    name: str
    value: float
    standard_error: float | None
    lower: float | None = None
    upper: float | None = None


class FitResponse(BaseModel):
    params: tuple[ParameterOut, ...]
    predictions: tuple[float, ...]
    residuals: tuple[float, ...]
    sse: float
    rmse: float
    #: ``null`` 表示该统计量在当前数据上无定义——原因见 ``warnings``。
    r2: float | None
    aic: float | None
    bic: float | None
    n: int
    dof: int
    iterations: int
    converged: bool
    latex: str = ""
    warnings: tuple[str, ...] = ()
