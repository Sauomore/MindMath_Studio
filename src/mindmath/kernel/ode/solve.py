"""ODE 初值问题求解（方案 §7.2）。

设计要点：

1. **刚性判定先于求解**：用初始点的 Jacobian 特征值估计刚性比，据此选
   ``RK45``（非刚性）或 ``Radau``（刚性）。v1.1 对所有方程都用同一个显式方法，
   刚性问题上要么算不动，要么静默给出错误结果。
2. **结果是数据，不是状态**：返回网格上的解值与诊断信息，调用方不需要知道
   scipy 的 ``OdeResult`` 长什么样。
3. **失败要报错**：不收敛、出现非有限值时抛结构化错误，而不是把半截数据
   当成功返回。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
import numpy.typing as npt
import sympy as sp
from scipy.integrate import solve_ivp
from sympy.core.function import AppliedUndef

from mindmath.kernel.errors import DomainError, NotConvergedError, UnsupportedEquationError
from mindmath.kernel.expr.ir import build_ir
from mindmath.kernel.expr.parser import parse_equation
from mindmath.kernel.ode.system import FirstOrderSystem, build_first_order_system

__all__ = [
    "MAX_POINTS",
    "MIN_POINTS",
    "STIFF_RATIO_THRESHOLD",
    "EventHit",
    "OdeRequest",
    "OdeSolution",
    "detect_stiffness",
    "solve_ode",
]

MIN_POINTS = 2
MAX_POINTS = 20_000

#: 刚性比超过该阈值即按刚性问题处理（§7.2）。
STIFF_RATIO_THRESHOLD = 1.0e3

#: 单特征值情形下用 |λ|·Δt 衡量刚性（一维问题没有「比值」可言）。
STIFF_TIMESCALE_THRESHOLD = 1.0e3

Method = Literal["auto", "RK45", "RK23", "DOP853", "Radau", "BDF", "LSODA"]

_EXPLICIT_METHODS = frozenset({"RK45", "RK23", "DOP853"})


@dataclass(frozen=True, slots=True)
class EventHit:
    """一次事件穿越。"""

    label: str
    time: float
    state: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class OdeRequest:
    """一次初值问题的完整描述。"""

    expression: str
    t_span: tuple[float, float]
    y0: tuple[float, ...]
    params: Mapping[str, float] = field(default_factory=dict)
    points: int = 400
    method: Method = "auto"
    rtol: float = 1.0e-6
    atol: float = 1.0e-9
    dependent: tuple[str, ...] = ()
    independent: tuple[str, ...] = ()
    #: 事件：`[{"expression": "y - 0.5", "direction": -1}]`。
    events: tuple[Mapping[str, object], ...] = ()


@dataclass(frozen=True, slots=True)
class OdeSolution:
    t: tuple[float, ...]
    #: 分量优先：y_components[i][j] 是第 i 个分量在 t[j] 时刻的值。
    #: 名字刻意起长——早期叫 y 时调用方很容易误读成「按时刻分组」，
    #: 取错轴会得到一个看起来合理却完全错误的数。
    y_components: tuple[tuple[float, ...], ...]
    labels: tuple[str, ...]
    independent: str
    method_used: str
    stiff: bool
    stiffness_ratio: float
    order: int
    events: tuple[EventHit, ...] = ()
    warnings: tuple[str, ...] = ()
    diagnostics: dict[str, float | int | str] = field(default_factory=dict)

    @property
    def t_end(self) -> float:
        return self.t[-1] if self.t else float("nan")

    @property
    def dimension(self) -> int:
        return len(self.labels)

    def state_at(self, index: int) -> tuple[float, ...]:
        """取第 index 个时刻的全部状态量。"""
        return tuple(component[index] for component in self.y_components)

    def series(self, label: str) -> tuple[float, ...]:
        """按标签取单个分量的时间序列（如 y 或 y′）。"""
        try:
            return self.y_components[self.labels.index(label)]
        except ValueError as exc:
            raise KeyError(f"没有名为 {label!r} 的分量，可选：{', '.join(self.labels)}") from exc


def detect_stiffness(
    system: FirstOrderSystem,
    t0: float,
    y0: npt.NDArray[np.float64],
    *,
    span: float | None = None,
) -> tuple[bool, float]:
    """用初始点 Jacobian 的特征值估计刚性比。

    刚性比 = max|Re λ| / min|Re λ|。纯虚特征值（如简谐振子）分母为 0，
    此时按非刚性处理——它确实是振荡问题，而非刚性问题。
    """
    if system.jacobian is None:
        return False, 1.0
    try:
        matrix = np.asarray(system.jacobian(t0, y0), dtype=float)
    except Exception:
        return False, 1.0
    if matrix.ndim != 2 or matrix.shape[0] != matrix.shape[1]:
        return False, 1.0
    real = np.abs(np.linalg.eigvals(matrix).real)
    real = real[real > 1e-12]
    if real.size == 0:
        return False, 1.0
    ratio = float(real.max() / real.min()) if real.size > 1 else 1.0
    stiff = ratio > STIFF_RATIO_THRESHOLD
    # 一维问题没有「比值」可言，但同样可能刚性：λ=-10⁴、区间 1 秒就是典型
    if span is not None and float(real.max()) * abs(span) > STIFF_TIMESCALE_THRESHOLD:
        stiff = True
    return stiff, ratio


class _EventCallable:
    """包一层，把方向与「不终止」告诉 scipy。

    scipy 通过回调对象上的 `direction` / `terminal` 属性读取这两项；
    直接在闭包上挂属性会让类型检查无法通过，也不好读。
    """

    def __init__(self, function: Callable[..., float], direction: int) -> None:
        self.function = function
        self.direction = direction
        self.terminal = False

    def __call__(self, t: float, state: npt.NDArray[np.float64]) -> float:
        return self.function(t, state)


def _event_components(system: FirstOrderSystem) -> dict[tuple[str, int], int]:
    """(因变量名, 阶数) → 状态分量下标。"""
    return {component: index for index, component in enumerate(system.components)}


def _compile_event(
    spec: Mapping[str, object],
    system: FirstOrderSystem,
    index: int,
    numeric_params: Mapping[str, float],
) -> tuple[Callable[..., float], int, str]:
    """把一条事件表达式编译成 scipy 需要的 `f(t, state) -> float`。

    事件表达式使用与方程相同的书写法：`y - 0.5`、`dy/dt - 0.1`。
    """
    text = str(spec.get("expression", "")).strip()
    if not text:
        raise UnsupportedEquationError("事件表达式为空", field="events", detail={"index": index})

    raw_direction = spec.get("direction", 0)
    try:
        direction = (
            int(str(raw_direction))
            if not isinstance(raw_direction, (int, float))
            else int(raw_direction)
        )
    except (TypeError, ValueError) as exc:
        raise UnsupportedEquationError(
            "事件方向必须是 -1、0 或 1", field="events", detail={"index": index}
        ) from exc
    if direction not in {-1, 0, 1}:
        raise UnsupportedEquationError(
            "事件方向必须是 -1、0 或 1",
            field="events",
            detail={"index": index, "direction": direction},
        )

    names = tuple(sorted({name for name, _ in system.components}))
    parsed = parse_equation(
        text,
        dependent=names,
        independent=(system.independent,),
        parameters=system.parameters,
    )
    residual = parsed.residual
    mapping = _event_components(system)
    substitutions: dict[sp.Expr, sp.Expr] = {}

    for derivative in residual.atoms(sp.Derivative):
        name = derivative.expr.func.name if isinstance(derivative.expr, AppliedUndef) else None
        if name is None:
            continue
        order = 0
        for variable in derivative.variables:
            order += int(variable[1]) if isinstance(variable, tuple) else 1
        position = mapping.get((name, order))
        if position is None:
            raise UnsupportedEquationError(
                f"事件表达式引用了 {name} 的 {order} 阶导数，但方程组里没有这个分量",
                field="events",
                detail={"index": index, "available": sorted(mapping)},
            )
        substitutions[derivative] = sp.Symbol(f"__e{position}")

    for application in list(residual.atoms(AppliedUndef)):
        position = mapping.get((application.func.name, 0))
        if position is not None:
            substitutions[application] = sp.Symbol(f"__e{position}")

    # 没有导数时，y 会被解析成普通符号；同样映射到 0 阶分量
    for position, (name, level) in enumerate(system.components):
        if level == 0:
            substitutions.setdefault(sp.Symbol(name), sp.Symbol(f"__e{position}"))

    residual = residual.subs(substitutions)
    residual = residual.subs({sp.Symbol(k): float(v) for k, v in numeric_params.items()})
    residual = sp.simplify(residual)

    state_symbols = tuple(sp.Symbol(f"__e{i}") for i in range(system.dimension))
    compiled = sp.lambdify(
        (sp.Symbol(system.independent), *state_symbols),
        residual,
        modules=["numpy", "scipy"],
    )

    def event(_t: float, state: npt.NDArray[np.float64]) -> float:
        return float(np.real(compiled(_t, *state)))

    return event, direction, text


def solve_ode(request: OdeRequest) -> OdeSolution:
    """求解初值问题。"""
    t0, t1 = request.t_span
    if not np.isfinite([t0, t1]).all():
        raise DomainError("时间区间必须是有限数", field="t_span")
    if t1 <= t0:
        raise DomainError(
            "结束时刻必须大于起始时刻",
            field="t_span",
            detail={"t0": t0, "t1": t1},
            hint="请交换前后两个时刻，或调整数值。",
        )
    if not MIN_POINTS <= request.points <= MAX_POINTS:
        raise DomainError(
            "输出点数超出允许范围",
            field="points",
            detail={"points": request.points, "min": MIN_POINTS, "max": MAX_POINTS},
        )
    if request.rtol <= 0 or request.atol <= 0:
        raise DomainError("容差必须为正数", field="tolerance")
    if request.rtol < 1e-12 or request.atol < 1e-14:
        raise DomainError(
            "容差过小，超出双精度能保证的范围",
            field="tolerance",
            detail={"rtol": request.rtol, "atol": request.atol},
            hint="建议 rtol 不小于 1e-12，atol 不小于 1e-14。",
        )

    parsed = parse_equation(
        request.expression,
        dependent=request.dependent,
        independent=request.independent,
        parameters=tuple(request.params),
    )
    ir = build_ir(parsed, raw=request.expression)
    system = build_first_order_system(parsed, ir, params=request.params)

    y0 = np.asarray(request.y0, dtype=float).ravel()
    if y0.size != system.dimension:
        raise DomainError(
            "初值个数与方程阶数不匹配",
            field="y0",
            detail={
                "expected": system.dimension,
                "received": int(y0.size),
                "labels": list(system.labels),
            },
            hint=(
                f"这是 {system.order} 阶方程，需要 {system.dimension} 个初值（"
                + "、".join(system.labels)
                + "）。"
            ),
        )
    if not np.isfinite(y0).all():
        raise DomainError("初值必须是有限数", field="y0")

    stiff, ratio = detect_stiffness(system, t0, y0, span=t1 - t0)
    method_used = ("Radau" if stiff else "RK45") if request.method == "auto" else request.method

    numeric_params = {name: float(request.params[name]) for name in system.parameters}
    event_functions: list[Callable[..., float]] = []
    event_directions: list[int] = []
    event_labels: list[str] = []
    for index, spec in enumerate(request.events):
        function, direction, label = _compile_event(spec, system, index, numeric_params)
        event_functions.append(function)
        event_directions.append(direction)
        event_labels.append(label)

    events_argument = [
        _EventCallable(function, direction)
        for function, direction in zip(event_functions, event_directions, strict=True)
    ] or None

    grid = np.linspace(t0, t1, request.points, dtype=float)
    solution = solve_ivp(
        system.function,
        (t0, t1),
        y0,
        method=method_used,
        t_eval=grid,
        rtol=request.rtol,
        atol=request.atol,
        dense_output=False,
        events=events_argument,
    )

    if not solution.success:
        raise NotConvergedError(
            "求解未能完成",
            detail={
                "method": method_used,
                "status": int(solution.status),
                "message": str(solution.message)[:200],
            },
            hint="可尝试放宽容差，或改用刚性方法（Radau/BDF）。",
        )

    values = np.asarray(solution.y, dtype=float)
    if values.shape[1] != grid.size:
        raise NotConvergedError(
            "求解器返回的点数与请求不一致",
            detail={"expected": int(grid.size), "received": int(values.shape[1])},
        )
    if not np.isfinite(values).all():
        raise NotConvergedError(
            "解中出现非有限值",
            hint="方程可能在该区间发散，或参数取值导致奇异。",
            detail={"method": method_used, "stiff": stiff},
        )

    detected: list[EventHit] = []
    if event_functions and hasattr(solution, "t_events") and solution.t_events is not None:
        for label, times, states in zip(
            event_labels, solution.t_events, solution.y_events, strict=True
        ):
            for moment, state in zip(times, states, strict=True):
                detected.append(
                    EventHit(
                        label=label,
                        time=float(moment),
                        state=tuple(float(value) for value in np.atleast_1d(state)),
                    )
                )
        detected.sort(key=lambda hit: hit.time)

    warnings: list[str] = list(ir.warnings)
    if stiff:
        warnings.append(f"检测到刚性（刚性比约 {ratio:.1e}），已使用隐式方法 {method_used}")
    if request.method in _EXPLICIT_METHODS and stiff:
        warnings.append("该问题刚性明显，显式方法的成本会显著高于隐式方法")

    return OdeSolution(
        t=tuple(float(value) for value in solution.t),
        y_components=tuple(tuple(float(value) for value in row) for row in values),
        labels=system.labels,
        independent=system.independent,
        method_used=method_used,
        stiff=stiff,
        stiffness_ratio=ratio,
        order=system.order,
        events=tuple(detected),
        warnings=tuple(warnings),
        diagnostics={
            "nfev": int(solution.nfev),
            "njev": int(getattr(solution, "njev", 0) or 0),
            "nlu": int(getattr(solution, "nlu", 0) or 0),
            "status": int(solution.status),
            "dimension": system.dimension,
        },
    )
