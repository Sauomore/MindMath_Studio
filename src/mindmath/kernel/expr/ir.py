"""方程中间表示与类型判定（方案 §6.1 / §6.3）。

判定的唯一依据是**导数结构**，与方程的中文名、描述、字符串内容无关。
v1.1 用 ``"d2y" in eq_str`` 之类的子串判断，导致预设自身就被分发到错误分支
（B-01/B-03/B-04/B-05）。这里换成结构化判定后，改名字不会改变行为。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import sympy as sp
from sympy.core.function import AppliedUndef

from mindmath.kernel.errors import UnsupportedEquationError
from mindmath.kernel.expr.parser import ParsedEquationSet

__all__ = ["EquationIR", "EquationKind", "build_ir", "classify"]

EquationKind = Literal["algebraic", "ode", "ode_system", "pde"]


@dataclass(frozen=True, slots=True)
class EquationIR:
    """方程的不可变结构描述。内核各求解器只接受它，不接受原始字符串。"""

    raw: str
    kind: EquationKind
    dependent: tuple[str, ...]
    independent: tuple[str, ...]
    parameters: tuple[str, ...]
    order: int
    linear: bool
    autonomous: bool
    latex: str
    nodes: int
    warnings: tuple[str, ...] = ()

    @property
    def is_scalar_ode(self) -> bool:
        return self.kind == "ode"


def _derivative_atoms(parsed: ParsedEquationSet) -> list[sp.Derivative]:
    atoms: list[sp.Derivative] = []
    for equation in parsed.equations:
        atoms.extend(equation.atoms(sp.Derivative))
    return atoms


def _derivative_order(derivative: sp.Derivative) -> int:
    order = 0
    for variable in derivative.variables:
        # sympy 会把单阶导数规范化为 (Symbol,) 而不是 ((Symbol, 1),)
        if isinstance(variable, tuple):
            order += int(variable[1])
        else:
            order += 1
    return order


def _is_linear(residual: sp.Expr, dependent: tuple[str, ...]) -> bool:
    """对因变量及其各阶导数是否线性。

    判据：残差对每个「基」（因变量函数或其一阶导数）求偏导后，系数里不得再出现
    因变量。这样 ``y*dy/dt`` 这种乘积项会被正确判为非线性。
    """
    if not dependent:
        return True
    # 只关心用户声明的未定义函数（y、u……）；exp/sin 这类内置函数不算
    dependent_functions = [
        atom
        for atom in residual.atoms(AppliedUndef)
        if getattr(atom.func, "name", None) in dependent
    ]
    derivatives = list(residual.atoms(sp.Derivative))
    bases: list[sp.Expr] = [*dependent_functions, *derivatives]

    for base in bases:
        try:
            coefficient = sp.diff(residual, base)
        except Exception:
            return False
        if derivatives and coefficient.has(*derivatives):
            return False
        for function in coefficient.atoms(AppliedUndef):
            if getattr(function.func, "name", None) in dependent:
                return False
    return True


def _is_autonomous(residual: sp.Expr, independent: tuple[str, ...]) -> bool:
    """是否显式依赖自变量。

    不能用 ``residual.free_symbols`` 直接判断：``Derivative(y(t), t)`` 的
    ``free_symbols`` 会把 ``t`` 也算进来。正确做法是先把「导数」与「未定义函数
    的应用」替换成哑变量，剩下的自由符号才是**显式**依赖。
    """
    if not independent:
        return True
    stripped = residual
    for derivative in stripped.atoms(sp.Derivative):
        stripped = stripped.subs(derivative, sp.Dummy())
    for application in list(stripped.atoms(AppliedUndef)):
        stripped = stripped.subs(application, sp.Dummy())
    dependent_symbols = {sp.Symbol(name) for name in independent}
    return not (dependent_symbols & stripped.free_symbols)


def build_ir(parsed: ParsedEquationSet, *, raw: str) -> EquationIR:
    """由解析结果构造 :class:`EquationIR`。"""
    residuals = [equation.lhs - equation.rhs for equation in parsed.equations]
    residual = sum(residuals, sp.Integer(0))
    derivatives = _derivative_atoms(parsed)
    dependent = tuple(parsed.dependent)
    independent = tuple(parsed.independent)

    if not derivatives:
        kind: EquationKind = "algebraic"
        order = 0
    elif len(independent) <= 1:
        kind = "ode" if len(dependent) <= 1 else "ode_system"
        order = max((_derivative_order(item) for item in derivatives), default=0)
    else:
        kind = "pde"
        order = max((_derivative_order(item) for item in derivatives), default=0)

    if kind == "algebraic" and not dependent:
        raise UnsupportedEquationError(
            "方程中既没有导数也没有因变量",
            field="expression",
            detail={"independent": list(independent)},
            hint="请写成 y = f(x) 的形式，或给出含导数的微分方程。",
        )

    autonomous = _is_autonomous(residual, independent)

    latex = " \\quad ".join(sp.latex(equation) for equation in parsed.equations)
    nodes = int(sp.count_ops(residual))

    return EquationIR(
        raw=raw,
        kind=kind,
        dependent=dependent,
        independent=independent,
        parameters=parsed.parameters,
        order=order,
        linear=_is_linear(residual, dependent),
        autonomous=autonomous,
        latex=latex,
        nodes=nodes,
        warnings=parsed.warnings,
    )


def classify(parsed: ParsedEquationSet, *, raw: str = "") -> EquationKind:
    """便捷入口：只取类型。"""
    return build_ir(parsed, raw=raw).kind
