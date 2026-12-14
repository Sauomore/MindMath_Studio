"""把方程 IR 转成一阶常微分方程组（方案 §7.1）。

任何 n 阶标量方程或耦合方程组都可以化为一阶组：

    y' = z1,  z1' = z2,  ...,  z_{n-1}' = f(t, y, z1, ..., z_{n-1})

这一步的正确性直接决定后面的解对不对。v1.1 在这里按方程名字选模板，
所以「一阶增长」被塞进衰减模板（B-01）、「简谐振动」被塞进带阻尼模板（B-03）。
新版只做**代数变形**，不掺任何预设。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt
import sympy as sp
from sympy.core.function import AppliedUndef

from mindmath.kernel.errors import UnsupportedEquationError
from mindmath.kernel.expr.ir import EquationIR
from mindmath.kernel.expr.parser import ParsedEquationSet

__all__ = ["FirstOrderSystem", "build_first_order_system"]

_MAX_DIMENSION = 64


@dataclass(frozen=True, slots=True)
class FirstOrderSystem:
    """编译后的一阶组。``rhs`` 只用于展示与诊断，数值求解走 ``function``。"""

    names: tuple[str, ...]
    labels: tuple[str, ...]
    #: 与 ``labels`` 一一对应的 (因变量名, 导数阶数)，用于把事件表达式里的
    #: ``y`` / ``dy/dt`` 映射到状态分量。
    components: tuple[tuple[str, int], ...]
    rhs: tuple[sp.Expr, ...]
    parameters: tuple[str, ...]
    independent: str
    order: int
    function: Callable[..., npt.NDArray[np.float64]] = field(repr=False)
    jacobian: Callable[..., npt.NDArray[np.float64]] | None = field(default=None, repr=False)

    @property
    def dimension(self) -> int:
        return len(self.rhs)


def _derivative_order(derivative: sp.Derivative) -> int:
    total = 0
    for variable in derivative.variables:
        total += int(variable[1]) if isinstance(variable, tuple) else 1
    return total


def _function_name(expression: sp.Expr) -> str | None:
    return expression.func.name if isinstance(expression, AppliedUndef) else None


def _derivative_levels(equations: tuple[sp.Eq, ...]) -> dict[str, int]:
    """每个因变量出现的最高导数阶数。"""
    levels: dict[str, int] = {}
    for equation in equations:
        for derivative in (equation.lhs - equation.rhs).atoms(sp.Derivative):
            name = _function_name(derivative.expr)
            if name is None:
                continue
            levels[name] = max(levels.get(name, 0), _derivative_order(derivative))
    return levels


def build_first_order_system(
    parsed: ParsedEquationSet,
    ir: EquationIR,
    *,
    params: Mapping[str, float] | None = None,
) -> FirstOrderSystem:
    """把解析结果编译成一阶组。"""
    if ir.kind == "algebraic":
        raise UnsupportedEquationError(
            "代数方程没有初值问题，不能用 ODE 求解器",
            field="expression",
            hint="请使用 /api/v2/kernel/curve 求曲线值。",
        )
    if ir.kind == "pde":
        raise UnsupportedEquationError(
            "这是偏微分方程，不能用 ODE 求解器",
            field="expression",
            detail={"independent": list(ir.independent)},
            hint="PDE 求解器尚未实现（P3-b）。",
        )
    if len(ir.independent) != 1:
        raise UnsupportedEquationError(
            "ODE 必须恰好有一个自变量",
            field="expression",
            detail={"independent": list(ir.independent)},
        )

    independent = sp.Symbol(ir.independent[0])
    levels = _derivative_levels(parsed.equations)
    if not levels:
        raise UnsupportedEquationError("方程中没有导数", field="expression")

    dimension = sum(levels.values())
    if dimension > _MAX_DIMENSION:
        raise UnsupportedEquationError(
            "方程组维度过高",
            field="expression",
            detail={"dimension": dimension, "limit": _MAX_DIMENSION},
        )

    # ── 状态变量：每个因变量的 0..n-1 阶 ──────────────────────
    ordered: list[tuple[str, int]] = []
    state: dict[tuple[str, int], sp.Dummy] = {}
    top: dict[str, sp.Symbol] = {}
    for name in sorted(levels):
        for level in range(levels[name]):
            key = (name, level)
            ordered.append(key)
            state[key] = sp.Dummy(f"{name}_{level}")
        top[name] = sp.Symbol(f"__top_{name}")

    # 撇号在 f-string 表达式里会被 3.11 当成语法错误，单独拼
    # 用 ASCII 撇号：U+2032 作 JSON 键时在非 UTF-8 工具链里会被弄坏，
    # 而用户实际输入的也是 ASCII 撇号（y'）
    prime = "'"
    labels = [name if level == 0 else name + prime * level for name, level in ordered]

    # ── 替换：函数应用 → 0 阶，低阶导数 → 对应状态，最高阶 → 临时符号 ──
    substitutions: dict[sp.Expr, sp.Expr] = {}
    for equation in parsed.equations:
        expression = equation.lhs - equation.rhs
        for application in expression.atoms(AppliedUndef):
            applied_name = _function_name(application)
            if applied_name is not None and applied_name in levels:
                substitutions[application] = state[(applied_name, 0)]
        for derivative in expression.atoms(sp.Derivative):
            base_name = _function_name(derivative.expr)
            if base_name is None or base_name not in levels:
                continue
            order = _derivative_order(derivative)
            if order < levels[base_name]:
                substitutions[derivative] = state[(base_name, order)]
            else:
                substitutions[derivative] = top[base_name]

    position = {key: index for index, key in enumerate(ordered)}
    rhs: list[sp.Expr] = [sp.Integer(0)] * dimension

    # ── 低阶：z_k' = z_{k+1} ──────────────────────────────────
    for name in levels:
        for level in range(levels[name] - 1):
            rhs[position[(name, level)]] = state[(name, level + 1)]

    # ── 最高阶：从方程里解出来 ────────────────────────────────
    assigned: set[tuple[str, int]] = set()
    for equation in parsed.equations:
        residual = (equation.lhs - equation.rhs).subs(substitutions)
        owners = [name for name in levels if top[name] in residual.free_symbols]
        if not owners:
            raise UnsupportedEquationError(
                "方程中没有可解的导数",
                field="expression",
                detail={"equation": str(equation)},
                hint="请检查方程是否真的含有该因变量的最高阶导数。",
            )
        if len(owners) > 1:
            raise UnsupportedEquationError(
                "同一个方程含有多个因变量的最高阶导数",
                field="expression",
                detail={"dependents": sorted(owners)},
                hint="请整理成「每个方程解出一个最高阶导数」的形式。",
            )
        name = owners[0]
        key = (name, levels[name] - 1)
        if key in assigned:
            raise UnsupportedEquationError(
                "同一个最高阶导数被两个方程定义",
                field="expression",
                detail={"dependent": name},
            )
        solutions = sp.solve(sp.Eq(residual, 0), top[name], dict=False)
        solutions = [item for item in solutions if not isinstance(item, dict)]
        if not solutions:
            raise UnsupportedEquationError(
                "无法从方程中解出最高阶导数",
                field="expression",
                detail={"equation": str(equation), "dependent": name},
                hint="请把方程整理成「最高阶导数 = 其余各项」的显式形式。",
            )
        distinct = list({sp.simplify(item) for item in solutions})
        if len(distinct) > 1:
            # 例如 (y'')² = -y 有两个分支：sqrt(-y) 与 -sqrt(-y)。
            # 随便挑一个会给出「看起来有解其实选错了分支」的结果。
            raise UnsupportedEquationError(
                "最高阶导数有多个解，无法确定取哪一支",
                field="expression",
                detail={
                    "dependent": name,
                    "solutions": [str(item) for item in distinct[:4]],
                    "count": len(distinct),
                },
                hint="请把方程改写成显式的「最高阶导数 = ...」，避免平方、开方等分支。",
            )
        rhs[position[key]] = sp.expand(distinct[0])
        assigned.add(key)

    unresolved = [
        f"{name} 的 {levels[name]} 阶导数"
        for name in levels
        if (name, levels[name] - 1) not in assigned
    ]
    if unresolved:
        raise UnsupportedEquationError(
            "缺少定义最高阶导数的方程",
            field="expression",
            detail={"missing": unresolved},
            hint="每个因变量的最高阶导数都必须由某个方程给出。",
        )

    # ── 编译 ────────────────────────────────────────────────
    state_symbols = tuple(state[key] for key in ordered)
    parameter_names = tuple(name for name in ir.parameters)
    parameter_symbols = tuple(sp.Symbol(name) for name in parameter_names)
    values = dict(params or {})
    absent = [name for name in parameter_names if name not in values]
    if absent:
        raise UnsupportedEquationError(
            "缺少参数取值",
            field="params",
            detail={"missing": absent, "required": list(parameter_names)},
            hint='请为每个参数提供数值，例如 {"k": 1.0}。',
        )
    numeric_values = tuple(float(values[name]) for name in parameter_names)

    arguments = (independent, *state_symbols, *parameter_symbols)
    raw_function = sp.lambdify(arguments, rhs, modules=["numpy", "scipy"], cse=True)
    raw_jacobian = sp.lambdify(
        arguments,
        sp.Matrix(rhs).jacobian(state_symbols),
        modules=["numpy", "scipy"],
        cse=True,
    )

    def function(_t: float, values_at_t: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        return np.asarray(raw_function(_t, *values_at_t, *numeric_values), dtype=float).ravel()

    def jacobian(_t: float, values_at_t: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        return np.asarray(raw_jacobian(_t, *values_at_t, *numeric_values), dtype=float)

    return FirstOrderSystem(
        names=tuple(str(symbol) for symbol in state_symbols),
        labels=tuple(labels),
        components=tuple(ordered),
        rhs=tuple(rhs),
        parameters=parameter_names,
        independent=ir.independent[0],
        order=ir.order,
        function=function,
        jacobian=jacobian,
    )
