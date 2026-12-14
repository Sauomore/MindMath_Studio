"""代数方程求值：把 ``y = f(x)`` 在区间上算成一串数（P2）。

与 v1.1 的三点差别：

1. 表达式先经过安全解析（§6.2），不再走 ``eval``；
2. 求值失败的点给出**原因**（``log_domain`` / ``div_zero`` …），而不是一片 ``nan``；
3. 预览与正式求解共用同一条链路，从结构上消除旧版 R-07
   （预览与求解用两套函数表，导致同一方程在预览里全为 nan）。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import sympy as sp

from mindmath.kernel.errors import DomainError, UnsupportedEquationError
from mindmath.kernel.expr.ir import build_ir
from mindmath.kernel.expr.parser import parse_equation
from mindmath.kernel.expr.safe_eval import DomainIssue, evaluate_over

__all__ = ["MAX_STEPS", "MIN_STEPS", "CurveResult", "evaluate_curve"]

MIN_STEPS = 2
MAX_STEPS = 20_000


@dataclass(frozen=True, slots=True)
class CurveResult:
    x: tuple[float, ...]
    y: tuple[float, ...]
    issues: tuple[DomainIssue, ...]
    warnings: tuple[str, ...]
    latex: str
    kind: str

    @property
    def finite_count(self) -> int:
        return sum(1 for value in self.y if not np.isnan(value))


def evaluate_curve(
    text: str,
    *,
    x_min: float = -5.0,
    x_max: float = 5.0,
    steps: int = 200,
    params: Mapping[str, float] | None = None,
    dependent: tuple[str, ...] = ("y",),
    independent: tuple[str, ...] = ("x",),
    derived: Mapping[str, str] | None = None,
) -> CurveResult:
    """在 ``[x_min, x_max]`` 上求值。"""
    if not np.isfinite([x_min, x_max]).all():
        raise DomainError("自变量范围必须是有限数", field="x_range")
    if x_max <= x_min:
        raise DomainError(
            "自变量范围的上限必须大于下限",
            field="x_range",
            detail={"x_min": x_min, "x_max": x_max},
            hint="请交换上下限，或调整数值。",
        )
    if not MIN_STEPS <= steps <= MAX_STEPS:
        raise DomainError(
            "采样点数超出允许范围",
            field="steps",
            detail={"steps": steps, "min": MIN_STEPS, "max": MAX_STEPS},
        )

    parsed = parse_equation(
        text,
        dependent=dependent,
        independent=independent,
        parameters=tuple(params or {}),
        derived=dict(derived or {}),
    )
    ir = build_ir(parsed, raw=text)
    if ir.kind != "algebraic":
        raise UnsupportedEquationError(
            "该方程不是代数方程，不能用曲线求值",
            field="expression",
            detail={"kind": ir.kind},
            hint="含导数的方程请使用求解器（ODE/PDE），而不是代数求值。",
        )

    equation = parsed.equations[0]
    target = dependent[0] if dependent else ""
    if isinstance(equation.lhs, sp.Symbol) and equation.lhs.name == target:
        expression = equation.rhs
    elif isinstance(equation.rhs, sp.Symbol) and equation.rhs.name == target:
        expression = equation.lhs
    else:
        raise UnsupportedEquationError(
            "只支持显式方程 y = f(x)",
            field="expression",
            detail={"lhs": str(equation.lhs), "dependent": target},
            hint="隐式方程（如 x**2 + y**2 = 1）的求根将在后续版本提供。",
        )

    independent_symbol = sp.Symbol(ir.independent[0])
    substitutions = {sp.Symbol(name): float(value) for name, value in (params or {}).items()}

    grid = np.linspace(x_min, x_max, steps, dtype=float)
    evaluation = evaluate_over(
        expression,
        independent_symbol,
        grid,
        substitutions=substitutions,
    )

    warnings = list(ir.warnings)
    if evaluation.issues:
        missing = {"log_domain": "对数定义域", "sqrt_domain": "根号定义域", "div_zero": "除零"}
        reasons = sorted({missing.get(issue.reason, issue.reason) for issue in evaluation.issues})
        warnings.append(f"{len(evaluation.issues)} 个点无定义（{'、'.join(reasons)}）")

    return CurveResult(
        x=tuple(float(value) for value in grid),
        y=evaluation.values,
        issues=evaluation.issues,
        warnings=tuple(warnings),
        latex=ir.latex,
        kind=ir.kind,
    )
