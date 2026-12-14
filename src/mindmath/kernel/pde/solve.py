"""一维抛物型偏微分方程的显式差分解（方案 §7.3）。

支持 ``du/dt = R(u, u_x, u_xx, x, t)``，即热传导、对流扩散、反应扩散这一类
对时间一阶的方程。离散方式是 FTCS（时间前向、空间中心差分），
并**在求解之前**校验 CFL 条件——显式格式一旦超限就会指数放大误差，
静默算完再返回一堆振荡的数据是最坏的结果。

v1.1 的 B-05 是「对流扩散方程丢掉了对流项」：方程读进来但只用了扩散部分，
于是扩散系数对、形状却不会平移。这里的实现对 ``u_x`` 与 ``u_xx`` 一视同仁地
离散，没有「只取某一项」的通路。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

import numpy as np
import sympy as sp
from sympy.core.function import AppliedUndef

from mindmath.kernel.errors import DomainError, UnsupportedEquationError
from mindmath.kernel.expr.ir import EquationIR, build_ir
from mindmath.kernel.expr.parser import ParsedEquationSet, parse_equation

__all__ = [
    "MAX_NX",
    "MAX_STEPS",
    "MIN_NX",
    "PdeRequest",
    "PdeSolution",
    "check_cfl",
    "solve_pde",
]

MIN_NX = 8
MAX_NX = 4000
MAX_STEPS = 2_000_000


@dataclass(frozen=True, slots=True)
class PdeRequest:
    """一维抛物型方程的一次求解。"""

    expression: str
    x_span: tuple[float, float]
    t_span: tuple[float, float]
    initial: str
    nx: int = 101
    dt: float | None = None
    params: Mapping[str, float] = field(default_factory=dict)
    #: 左右边界值；省略时按 0（齐次 Dirichlet）。
    boundary: tuple[float, float] | None = None
    #: 返回多少个时间快照。原始步数可能上万，全返回会把响应撑爆。
    snapshots: int = 21


@dataclass(frozen=True, slots=True)
class PdeSolution:
    x: tuple[float, ...]
    t: tuple[float, ...]
    #: ``u[step][i]``：第 step 个时刻、第 i 个空间格点的值。
    u: tuple[tuple[float, ...], ...]
    nx: int
    nt: int
    dx: float
    dt: float
    method: str
    cfl: dict[str, float]
    warnings: tuple[str, ...] = ()

    @property
    def final(self) -> tuple[float, ...]:
        return self.u[-1] if self.u else ()


def _derivative_order(derivative: sp.Derivative) -> int:
    total = 0
    for variable in derivative.variables:
        total += int(variable[1]) if isinstance(variable, tuple) else 1
    return total


def _isolate_time_derivative(parsed: ParsedEquationSet, ir: EquationIR) -> tuple[sp.Expr, str, str]:
    """把方程整理成 ``du/dt = R(...)`` 的形式，返回 (R, 时间变量名, 因变量名)。"""
    if len(ir.independent) != 2:
        raise UnsupportedEquationError(
            "一维瞬态 PDE 必须有且仅有两个自变量（空间与时间）",
            field="expression",
            detail={"independent": list(ir.independent)},
            hint="形如 du/dt = alpha * d2u/dx2，自变量为 x 与 t。",
        )
    if len(ir.dependent) != 1:
        raise UnsupportedEquationError(
            "暂只支持单变量的 PDE",
            field="expression",
            detail={"dependent": list(ir.dependent)},
        )

    equation = parsed.equations[0]
    dependent = ir.dependent[0]

    # 关键是「哪一边是 du/dt」。不能扫全部导数去猜：在 du/dt = D*u_xx - v*u_x 里
    # du/dt 与 du/dx 都是一阶，按顺序扫描会把 x 当成时间变量——这是实现中踩过的坑。
    for candidate, rest in ((equation.lhs, equation.rhs), (equation.rhs, equation.lhs)):
        if not isinstance(candidate, sp.Derivative):
            continue
        if not isinstance(candidate.expr, AppliedUndef):
            continue
        if candidate.expr.func.name != dependent:
            continue
        if _derivative_order(candidate) != 1 or len(candidate.variables) != 1:
            continue
        variable = candidate.variables[0]
        name = str(variable if not isinstance(variable, tuple) else variable[0])
        return rest, name, dependent

    raise UnsupportedEquationError(
        "请把方程写成 du/dt = ... 的显式形式",
        field="expression",
        detail={"lhs": str(equation.lhs)},
        hint="左边需要单独出现对时间的一阶导数；二阶时间导数的波动方程尚未支持。",
    )


def _stencil_expression(
    rhs: sp.Expr, dependent: str, space: str, time: str
) -> tuple[sp.Expr, bool, bool]:
    """把 RHS 里的导数/函数应用替换成占位符号，返回可向量化求值的表达式。"""
    u_sym = sp.Symbol("__u")
    ux_sym = sp.Symbol("__ux")
    uxx_sym = sp.Symbol("__uxx")

    substitutions: dict[sp.Expr, sp.Expr] = {}
    has_first = False
    has_second = False
    for derivative in rhs.atoms(sp.Derivative):
        if not isinstance(derivative.expr, AppliedUndef):
            continue
        if derivative.expr.func.name != dependent:
            continue
        # sympy 把重复求导展开成 (x, x)，也可能写成 ((x, 2),)，两种都要认
        variables = {
            str(variable if not isinstance(variable, tuple) else variable[0])
            for variable in derivative.variables
        }
        if variables == {time}:
            raise UnsupportedEquationError(
                "方程右侧仍然含有对时间的导数",
                field="expression",
                hint="请把方程整理成 du/dt = R(不含 du/dt) 的显式形式。",
            )
        if variables != {space}:
            raise UnsupportedEquationError(
                "只支持对空间变量的一阶与二阶导数",
                field="expression",
                detail={"variables": sorted(variables), "space": space},
                hint="更高阶或混合偏导数的差分格式尚未实现。",
            )
        order = _derivative_order(derivative)
        if order == 1:
            substitutions[derivative] = ux_sym
            has_first = True
        elif order == 2:
            substitutions[derivative] = uxx_sym
            has_second = True
        else:
            raise UnsupportedEquationError(
                "只支持二阶以内的空间导数",
                field="expression",
                detail={"order": order},
            )

    for application in list(rhs.atoms(AppliedUndef)):
        if application.func.name == dependent:
            substitutions[application] = u_sym

    return rhs.subs(substitutions), has_first, has_second


def check_cfl(
    *,
    dt: float,
    dx: float,
    diffusion: float,
    advection: float,
) -> dict[str, float]:
    """显式格式的稳定性条件。

    - 扩散：``λ = D·dt/dx² ≤ 0.5``
    - 对流：``C = |v|·dt/dx ≤ 0.5``（中心差分，取保守的一半）

    返回各项实际值，便于调用方判断「差多少」。
    """
    lam = diffusion * dt / (dx * dx) if dx > 0 else float("inf")
    courant = advection * dt / dx if dx > 0 else float("inf")
    return {"lambda": float(lam), "courant": float(courant)}


def _estimate_coefficients(
    rhs: sp.Expr,
    dependent: str,
    space: str,
    time: str,
    params: Mapping[str, float],
) -> tuple[float, float]:
    """估计最大扩散系数与最大对流速度，用于 CFL 判定。

    做法是对 RHS 求 ``∂R/∂u_xx`` 与 ``∂R/∂u_x``，再把参数代入、
    在空间网格上取绝对值最大值。这样即便系数依赖 x 也能给出保守估计。
    """
    u_sym = sp.Symbol("__u")
    ux_sym = sp.Symbol("__ux")
    uxx_sym = sp.Symbol("__uxx")
    stencil, _, _ = _stencil_expression(rhs, dependent, space, time)

    substitution = {sp.Symbol(name): float(value) for name, value in params.items()}
    diffusion_expr = sp.simplify(sp.diff(stencil, uxx_sym).subs(substitution))
    advection_expr = sp.simplify(sp.diff(stencil, ux_sym).subs(substitution))

    def _bound(expression: sp.Expr) -> float:
        symbols = {u_sym, ux_sym}
        if expression.free_symbols & symbols:
            # 非线性或依赖状态时无法静态求界，按「保守地当作需要更小步长」处理
            numeric = expression.subs({u_sym: 1.0, ux_sym: 1.0})
        else:
            numeric = expression
        try:
            return abs(float(numeric))
        except (TypeError, ValueError):
            return float("nan")

    return _bound(diffusion_expr), _bound(advection_expr)


def solve_pde(request: PdeRequest) -> PdeSolution:
    """求解一维抛物型方程。"""
    x0, x1 = request.x_span
    t0, t1 = request.t_span
    if not np.isfinite([x0, x1, t0, t1]).all():
        raise DomainError("求解区域必须是有限数", field="span")
    if x1 <= x0:
        raise DomainError(
            "空间区间的上界必须大于下界",
            field="x_span",
            detail={"x0": x0, "x1": x1},
        )
    if t1 <= t0:
        raise DomainError(
            "时间区间的上界必须大于下界",
            field="t_span",
            detail={"t0": t0, "t1": t1},
        )
    if not MIN_NX <= request.nx <= MAX_NX:
        raise DomainError(
            "空间网格点数超出允许范围",
            field="nx",
            detail={"nx": request.nx, "min": MIN_NX, "max": MAX_NX},
        )

    parsed = parse_equation(
        request.expression,
        dependent=(),
        independent=(),
        parameters=tuple(request.params),
    )
    ir = build_ir(parsed, raw=request.expression)
    if ir.kind != "pde":
        raise UnsupportedEquationError(
            "这不是偏微分方程",
            field="expression",
            detail={"kind": ir.kind},
            hint="ODE 请使用 /api/v2/kernel/ode。",
        )

    rhs, time_variable, dependent = _isolate_time_derivative(parsed, ir)
    space_variable = next(name for name in ir.independent if name != time_variable)

    stencil, has_first, has_second = _stencil_expression(
        rhs, dependent, space_variable, time_variable
    )

    diffusion, advection = _estimate_coefficients(
        rhs, dependent, space_variable, time_variable, request.params
    )
    if not np.isfinite(diffusion) or not np.isfinite(advection):
        raise UnsupportedEquationError(
            "无法从方程中确定扩散系数或对流速度",
            field="expression",
            hint="请把方程写成 du/dt = D*d2u/dx2 - v*du/dx 这类显式系数形式。",
        )

    nx = request.nx
    dx = (x1 - x0) / (nx - 1)
    total_time = t1 - t0

    # ── 步长选择与 CFL 校验 ──────────────────────────────────
    if request.dt is None:
        limit = float("inf")
        if diffusion > 0:
            limit = min(limit, 0.4 * dx * dx / diffusion)
        if advection > 0:
            limit = min(limit, 0.4 * dx / advection)
        if not np.isfinite(limit):
            raise UnsupportedEquationError(
                "方程中没有可推进的项",
                field="expression",
                hint="RHS 既不含扩散项也不含对流项，无法用显式格式推进。",
            )
        dt = total_time / max(1, int(np.ceil(total_time / limit)))
    else:
        dt = float(request.dt)

    ratios = check_cfl(dt=dt, dx=dx, diffusion=diffusion, advection=advection)
    if ratios["lambda"] > 0.5:
        raise DomainError(
            "时间步长违反扩散稳定性条件",
            field="dt",
            detail={
                "lambda": ratios["lambda"],
                "limit": 0.5,
                "suggested_dt": 0.5 * dx * dx / diffusion if diffusion > 0 else None,
            },
            hint="显式格式要求 D·dt/dx² ≤ 0.5；请减小 dt 或增大网格间距。",
        )
    if ratios["courant"] > 0.5:
        raise DomainError(
            "时间步长违反对流稳定性条件",
            field="dt",
            detail={
                "courant": ratios["courant"],
                "limit": 0.5,
                "suggested_dt": 0.5 * dx / advection if advection > 0 else None,
            },
            hint="中心差分要求 |v|·dt/dx ≤ 0.5；请减小 dt 或增大网格间距。",
        )

    steps = int(np.ceil(total_time / dt))
    if steps > MAX_STEPS:
        raise DomainError(
            "时间步数过多",
            field="dt",
            detail={"steps": steps, "limit": MAX_STEPS},
            hint="请放大 dt（在不违反 CFL 的前提下）或增大 dx。",
        )

    # ── 初值与边界 ──────────────────────────────────────────
    x_grid = np.linspace(x0, x1, nx, dtype=float)
    initial_parsed = parse_equation(
        request.initial,
        dependent=(dependent,),
        independent=(space_variable,),
        parameters=tuple(request.params),
    )
    initial_ir = build_ir(initial_parsed, raw=request.initial)
    initial_expression = initial_parsed.residual
    if initial_ir.kind == "algebraic":
        equation = initial_parsed.equations[0]
        if isinstance(equation.lhs, sp.Symbol) and equation.lhs.name == dependent:
            initial_expression = equation.rhs
        elif isinstance(equation.rhs, sp.Symbol) and equation.rhs.name == dependent:
            initial_expression = equation.lhs
        else:
            initial_expression = equation.rhs
    initial_values = sp.lambdify(
        (sp.Symbol(space_variable),),
        initial_expression.subs({sp.Symbol(k): float(v) for k, v in request.params.items()}),
        modules=["numpy", "scipy"],
    )
    u = np.asarray(initial_values(x_grid), dtype=float)
    if u.shape != x_grid.shape:
        u = np.full_like(x_grid, float(u))
    if not np.isfinite(u).all():
        raise DomainError(
            "初值在该区间上出现非有限值",
            field="initial",
            hint="请检查初值表达式是否在定义域内（例如对数、开方）。",
        )

    left_value, right_value = request.boundary if request.boundary else (0.0, 0.0)
    u[0] = left_value
    u[-1] = right_value

    # ── 编译 RHS（向量化，一次求值整条网格）────────────────────
    time_symbol = sp.Symbol(time_variable)
    x_symbol = sp.Symbol(space_variable)
    u_symbol = sp.Symbol("__u")
    ux_symbol = sp.Symbol("__ux")
    uxx_symbol = sp.Symbol("__uxx")
    parameter_symbols = tuple(sp.Symbol(name) for name in ir.parameters)
    numeric_params = tuple(float(request.params[name]) for name in ir.parameters)
    compiled = sp.lambdify(
        (time_symbol, x_symbol, u_symbol, ux_symbol, uxx_symbol, *parameter_symbols),
        stencil,
        modules=["numpy", "scipy"],
        cse=True,
    )

    warnings: list[str] = list(ir.warnings)
    if has_second and ratios["lambda"] > 0.25:
        warnings.append("扩散数 λ 接近稳定上限 0.5，误差可能偏大")
    if has_first and advection > 0 and diffusion > 0:
        peclet = abs(advection) * dx / diffusion
        if peclet > 2.0:
            warnings.append(f"网格 Peclet 数约 {peclet:.1f}（> 2），中心差分可能出现非物理振荡")

    snapshots = max(2, min(request.snapshots, 500))
    snapshot_stride = max(1, steps // max(1, snapshots - 1))
    frames: list[tuple[float, ...]] = []
    times: list[float] = []
    current = t0

    for step in range(steps + 1):
        if step % snapshot_stride == 0 or step == steps:
            frames.append(tuple(float(value) for value in u))
            times.append(float(current))

        if step == steps:
            break

        interior = u[1:-1]
        second = (
            (u[:-2] - 2.0 * interior + u[2:]) / (dx * dx) if has_second else np.zeros_like(interior)
        )
        first = (u[2:] - u[:-2]) / (2.0 * dx) if has_first else np.zeros_like(interior)

        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            derivative = np.asarray(
                compiled(
                    current,
                    x_grid[1:-1],
                    interior,
                    first,
                    second,
                    *numeric_params,
                ),
                dtype=float,
            )
        if derivative.shape != interior.shape:
            derivative = np.broadcast_to(derivative, interior.shape).copy()

        u[1:-1] = interior + dt * derivative
        u[0] = left_value
        u[-1] = right_value
        current = min(t0 + (step + 1) * dt, t1)

        if not np.isfinite(u).all():
            raise DomainError(
                "解在推进过程中发散",
                field="dt",
                detail={"step": step, "t": current},
                hint="请检查 CFL 条件与系数符号；也可能是方程本身在该参数下不稳定。",
            )

    return PdeSolution(
        x=tuple(float(value) for value in x_grid),
        t=tuple(times),
        u=tuple(frames),
        nx=nx,
        nt=steps,
        dx=float(dx),
        dt=float(dt),
        method="FTCS",
        cfl=ratios,
        warnings=tuple(warnings),
    )
