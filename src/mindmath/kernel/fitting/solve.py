"""非线性最小二乘拟合（方案 §6.5）。

三个与 v1.1 不同的决定：

1. **统计量算不出来就明确说算不出来**。``SS_tot = 0`` 时 R² 无定义（B-02）、
   完美拟合时 AIC 无定义（B-06）。这里不让它们变成 0 或 -inf，而是返回
   ``None`` 并把原因写进 warnings——拟合本身是成功的，只是这个指标不适用。
2. **不收敛要报错**。参数没收敛时给出的曲线没有意义，不能当结果返回。
3. **参数顺序由模型文本决定**，不依赖调用方传入的顺序，避免「结果对但标签错位」。
"""

from __future__ import annotations

import warnings as warnings_module
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import numpy.typing as npt
import sympy as sp
from scipy.optimize import curve_fit

from mindmath.kernel import metrics
from mindmath.kernel.errors import DomainError, NotConvergedError, UndefinedStatisticError
from mindmath.kernel.expr.ir import build_ir
from mindmath.kernel.expr.parser import parse_equation
from mindmath.kernel.expr.symbols import infer_parameters

__all__ = ["FitRequest", "FitResult", "ParameterEstimate", "fit_model"]

MIN_POINTS = 3
MAX_POINTS = 200_000


@dataclass(frozen=True, slots=True)
class FitRequest:
    """一次拟合。``params`` 为空时从模型文本自动推断。"""

    model: str
    x: Sequence[float]
    y: Sequence[float]
    params: tuple[str, ...] = ()
    p0: Mapping[str, float] = field(default_factory=dict)
    bounds: Mapping[str, tuple[float | None, float | None]] = field(default_factory=dict)
    sigma: Sequence[float] | None = None
    dependent: tuple[str, ...] = ("y",)
    independent: tuple[str, ...] = ("x",)


@dataclass(frozen=True, slots=True)
class ParameterEstimate:
    name: str
    value: float
    standard_error: float | None
    lower: float | None = None
    upper: float | None = None


@dataclass(frozen=True, slots=True)
class FitResult:
    params: tuple[ParameterEstimate, ...]
    predictions: tuple[float, ...]
    residuals: tuple[float, ...]
    sse: float
    rmse: float
    #: ``None`` 表示该统计量在当前数据上无定义（见 warnings）。
    r2: float | None
    aic: float | None
    bic: float | None
    n: int
    dof: int
    iterations: int
    converged: bool
    warnings: tuple[str, ...] = ()
    latex: str = ""

    def parameter(self, name: str) -> ParameterEstimate:
        for estimate in self.params:
            if estimate.name == name:
                return estimate
        raise KeyError(f"没有名为 {name!r} 的参数，可选：{', '.join(p.name for p in self.params)}")


def _as_array(values: Sequence[float], label: str) -> npt.NDArray[np.float64]:
    array = np.asarray(values, dtype=float).ravel()
    if not np.isfinite(array).all():
        raise DomainError(f"{label} 中包含非有限值", field=label)
    return array


def fit_model(request: FitRequest) -> FitResult:
    """对 ``model`` 做非线性最小二乘拟合。"""
    x = _as_array(request.x, "x")
    y = _as_array(request.y, "y")
    if x.size != y.size:
        raise DomainError(
            "x 与 y 的长度不一致",
            field="data",
            detail={"len_x": int(x.size), "len_y": int(y.size)},
        )
    if x.size < MIN_POINTS:
        raise DomainError(
            "样本太少，无法拟合",
            field="data",
            detail={"n": int(x.size), "min": MIN_POINTS},
            hint="至少需要 3 个数据点。",
        )
    if x.size > MAX_POINTS:
        raise DomainError(
            "样本过多",
            field="data",
            detail={"n": int(x.size), "max": MAX_POINTS},
        )

    independent = request.independent[0]
    dependent = request.dependent[0]

    names = request.params or infer_parameters(
        request.model, dependent=request.dependent, independent=request.independent
    )
    if not names:
        raise DomainError(
            "模型中没有可估参数",
            field="model",
            hint="形如 y = a*x + b 的模型至少应包含一个参数。",
        )

    parsed = parse_equation(
        request.model,
        dependent=request.dependent,
        independent=request.independent,
        parameters=names,
    )
    ir = build_ir(parsed, raw=request.model)
    if ir.kind != "algebraic":
        raise DomainError(
            "只能对代数模型做拟合",
            field="model",
            detail={"kind": ir.kind},
            hint="含导数的方程请使用求解器，而不是拟合。",
        )

    equation = parsed.equations[0]
    if isinstance(equation.lhs, sp.Symbol) and equation.lhs.name == dependent:
        expression = equation.rhs
    elif isinstance(equation.rhs, sp.Symbol) and equation.rhs.name == dependent:
        expression = equation.lhs
    else:
        raise DomainError(
            "模型需要写成 y = f(x) 的显式形式",
            field="model",
            detail={"lhs": str(equation.lhs)},
        )

    x_symbol = sp.Symbol(independent)
    parameter_symbols = tuple(sp.Symbol(name) for name in names)
    # 参数顺序以 names 为准，避免「值对但标签错位」
    compiled = sp.lambdify(
        (x_symbol, *parameter_symbols), expression, modules=["numpy", "scipy"], cse=True
    )

    def model_function(x_value: npt.NDArray[np.float64], *values: float) -> Any:
        return compiled(x_value, *values)

    p0 = np.array([float(request.p0.get(name, 1.0)) for name in names], dtype=float)
    lower: list[float] = []
    upper: list[float] = []
    for name in names:
        low, high = request.bounds.get(name, (None, None))
        lower.append(-np.inf if low is None else float(low))
        upper.append(np.inf if high is None else float(high))
    if np.any(p0 < np.asarray(lower)) or np.any(p0 > np.asarray(upper)):
        raise DomainError(
            "初始值落在边界之外",
            field="p0",
            detail={"p0": dict(zip(names, p0.tolist(), strict=True))},
        )

    sigma = None if request.sigma is None else _as_array(request.sigma, "sigma")
    if sigma is not None:
        if sigma.size != x.size:
            raise DomainError("sigma 长度必须与数据一致", field="sigma")
        if np.any(sigma <= 0):
            raise DomainError("sigma 必须为正", field="sigma")

    try:
        # 协方差估不出来时 scipy 会发 OptimizeWarning；我们已经在下面显式处理，
        # 不需要它再往日志里刷
        with np.errstate(all="ignore"), warnings_module.catch_warnings():
            from scipy.optimize import OptimizeWarning

            warnings_module.simplefilter("ignore", OptimizeWarning)
            optimal, covariance, info, message, ier = curve_fit(
                model_function,
                x,
                y,
                p0=p0,
                sigma=sigma,
                absolute_sigma=sigma is not None,
                bounds=(lower, upper),
                maxfev=20000,
                full_output=True,
            )
    except RuntimeError as exc:
        raise NotConvergedError(
            "拟合未收敛",
            detail={"params": list(names), "p0": dict(zip(names, p0.tolist(), strict=True))},
            hint="请调整初始值或参数边界；也可先画散点图估计量级。",
        ) from exc
    except ValueError as exc:
        raise DomainError(
            "拟合输入不合法",
            field="model",
            detail={"error": str(exc)[:200]},
        ) from exc

    # ier: 1-4 表示收敛；5 是达到最大迭代次数，0 是输入不合法
    if int(ier) not in {1, 2, 3, 4}:
        raise NotConvergedError(
            "拟合未收敛",
            detail={"ier": int(ier), "message": str(message)[:200]},
            hint="请调整初始值或参数边界；也可先画散点图估计量级。",
        )

    with np.errstate(all="ignore"):
        predictions = np.asarray(model_function(x, *optimal), dtype=float)
    if predictions.shape != x.shape:
        predictions = np.broadcast_to(predictions, x.shape).copy()
    if not np.isfinite(predictions).all():
        raise NotConvergedError(
            "拟合结果在数据点上出现非有限值",
            hint="模型可能在该区间无定义（例如对数、除零）。",
        )

    residuals = y - predictions
    residual_sse = float(np.sum(residuals**2))
    n = int(x.size)
    k = len(names)
    dof = n - k if n > k else 0

    warnings: list[str] = []
    if n <= k:
        warnings.append(f"样本数 {n} 不多于参数个数 {k}，拟合结果是退化的")

    standard_errors: list[float | None] = [None] * k
    if covariance is not None and np.isfinite(covariance).all():
        diagonal = np.diag(covariance)
        if np.all(diagonal >= 0):
            standard_errors = [float(np.sqrt(value)) for value in diagonal]
    else:
        warnings.append("协方差矩阵不可用，参数标准误未给出")

    r2_value: float | None
    try:
        r2_value = metrics.r2_score(y.tolist(), predictions.tolist())
    except UndefinedStatisticError as exc:
        r2_value = None
        warnings.append(f"R² 无定义：{exc.message}")

    aic_value: float | None
    bic_value: float | None
    # 数值意义上「完美拟合」：SSE 已降到浮点噪声量级。
    # 只判断 SSE == 0 不够——数据经过一次 JSON 往返就会产生 1e-30 的残差，
    # 此时 AIC 会给出一个「有限但毫无意义」的巨大负数。
    total_variation = metrics.sst(y.tolist())
    numerically_perfect = residual_sse <= 1e-12 * max(total_variation, 1.0)
    try:
        if numerically_perfect:
            raise UndefinedStatisticError(
                "残差平方和已达到数值零（完美拟合），AIC/BIC 无定义",
                code="PERFECT_FIT",
            )
        aic_value = metrics.aic(n, residual_sse, k)
        bic_value = metrics.bic(n, residual_sse, k)
    except UndefinedStatisticError as exc:
        aic_value = None
        bic_value = None
        warnings.append(f"AIC/BIC 无定义：{exc.message}")

    estimates = tuple(
        ParameterEstimate(
            name=name,
            value=float(value),
            standard_error=standard_errors[index],
            lower=request.bounds.get(name, (None, None))[0],
            upper=request.bounds.get(name, (None, None))[1],
        )
        for index, (name, value) in enumerate(zip(names, optimal, strict=True))
    )

    return FitResult(
        params=estimates,
        predictions=tuple(float(value) for value in predictions),
        residuals=tuple(float(value) for value in residuals),
        sse=residual_sse,
        rmse=float(np.sqrt(residual_sse / n)),
        r2=r2_value,
        aic=aic_value,
        bic=bic_value,
        n=n,
        dof=dof,
        iterations=int(dict(info).get("nfev", 0)),
        converged=True,
        warnings=tuple(warnings),
        latex=ir.latex,
    )
