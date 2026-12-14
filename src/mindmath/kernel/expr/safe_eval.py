"""把 SymPy 表达式编译为向量化的数值函数，并给出定义域诊断（方案 §6.2.2）。

为什么可以放心用 ``lambdify``：它的输入是**已通过白名单校验并构造出来的
SymPy 表达式**，不是用户文本。信任边界在解析阶段就已经收紧了。
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, cast

import numpy as np
import numpy.typing as npt
import sympy as sp

from mindmath.kernel.errors import DomainError

logger = logging.getLogger(__name__)

__all__ = [
    "DomainIssue",
    "DomainReason",
    "EvaluationResult",
    "compile_function",
    "domain_issues",
    "evaluate_over",
]

#: 无定义的三种原因。与 ``schemas/kernel.py`` 的线上契约保持一致。
DomainReason = Literal["log_domain", "sqrt_domain", "div_zero"]


@dataclass(frozen=True, slots=True)
class DomainIssue:
    """一个定义域告警：位置 + 原因 + 具体子表达式。"""

    position: int
    reason: DomainReason
    expression: str

    def to_dict(self) -> dict[str, Any]:
        return {"position": self.position, "reason": self.reason, "expression": self.expression}


@dataclass(frozen=True, slots=True)
class EvaluationResult:
    """一次求值的结果。非有限值统一表示为 ``nan`` 并附诊断，绝不静默丢弃。"""

    values: tuple[float, ...]
    issues: tuple[DomainIssue, ...]
    symbolic: str

    @property
    def finite_count(self) -> int:
        return sum(1 for value in self.values if not np.isnan(value))


def compile_function(
    expression: sp.Expr,
    variables: tuple[sp.Symbol, ...],
    *,
    substitutions: Mapping[sp.Symbol, float] | None = None,
) -> Callable[..., Any]:
    """把表达式编译为 numpy 可调用对象。

    已代入的符号会被剔除出参数列表；全部代入后得到常量表达式时返回零参数函数。
    """
    target = expression.subs(dict(substitutions)) if substitutions else expression
    remaining = tuple(symbol for symbol in variables if symbol in target.free_symbols)
    return cast(
        "Callable[..., Any]",
        sp.lambdify(remaining, target, modules=["numpy", "scipy"], cse=True),
    )


def _as_float(value: Any) -> float:
    try:
        number = float(np.real(value))
    except (TypeError, ValueError):
        return float("nan")
    return number if np.isfinite(number) else float("nan")


def _arguments_of(expression: sp.Expr, kind: type[sp.Function]) -> list[sp.Expr]:
    return [atom.args[0] for atom in expression.atoms(kind)]


def _domain_checks(
    expression: sp.Expr,
) -> list[tuple[DomainReason, Callable[[float], bool], sp.Expr]]:
    """列出「会让表达式无定义」的子表达式及其判据。"""
    checks: list[tuple[DomainReason, Callable[[float], bool], sp.Expr]] = []
    for argument in _arguments_of(expression, sp.log):
        checks.append(("log_domain", lambda value: value <= 0.0, argument))
    # 注意：SymPy 会把 sqrt(x) 规范化为 x**(1/2)，不能靠 atoms(sp.sqrt) 去找
    for power in expression.atoms(sp.Pow):
        exponent = power.exp
        if exponent == sp.Rational(1, 2):
            checks.append(("sqrt_domain", lambda value: value < 0.0, power.base))
        elif exponent.is_number and float(exponent) < 0:
            checks.append(("div_zero", lambda value: value == 0.0, power.base))
    return checks


def domain_issues(
    expression: sp.Expr,
    independent: sp.Symbol,
    values: npt.NDArray[np.float64],
) -> tuple[DomainIssue, ...]:
    """逐点找出定义域违规：``log(≤0)``、``sqrt(<0)``、分母为 0。"""
    grid = np.asarray(values, dtype=float)
    issues: list[DomainIssue] = []

    for reason, violated, argument in _domain_checks(expression):
        function = sp.lambdify((independent,), argument, modules=["numpy", "scipy"])
        try:
            evaluated = np.asarray(function(grid), dtype=float)
        except Exception:
            logger.debug("子表达式求值失败，跳过该定义域检查: %s", argument, exc_info=True)
            continue
        if evaluated.shape != grid.shape:
            # 参数化的常量参数（如 log(k)）无法按点判定，跳过
            continue
        for position, value in enumerate(evaluated):
            if not np.isnan(value) and violated(float(value)):
                issues.append(
                    DomainIssue(position=position, reason=reason, expression=str(argument))
                )
    return tuple(issues)


def evaluate_over(
    expression: sp.Expr,
    independent: sp.Symbol,
    values: npt.NDArray[np.float64],
    *,
    substitutions: Mapping[sp.Symbol, float] | None = None,
    raise_on_empty: bool = False,
) -> EvaluationResult:
    """在给定网格上求值，把非有限值转成 ``nan`` 并附定义域诊断。"""
    grid = np.asarray(values, dtype=float)
    function = compile_function(expression, (independent,), substitutions=substitutions)
    target = expression.subs(dict(substitutions)) if substitutions else expression
    arguments: tuple[npt.NDArray[np.float64], ...] = (
        (grid,) if independent in target.free_symbols else ()
    )

    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        try:
            raw = function(*arguments)
        except Exception as exc:
            raise DomainError(
                "表达式在该区间内无法求值",
                detail={"error": type(exc).__name__},
                hint="请缩小自变量范围，或检查表达式是否在该区间有定义。",
            ) from exc

    array = np.atleast_1d(np.asarray(raw, dtype=float))
    if array.shape != grid.shape:
        # 常量结果（如 a=2 时 y=a）需要铺满网格
        array = np.broadcast_to(array, grid.shape).copy()

    issues = domain_issues(expression, independent, grid)
    result = tuple(_as_float(value) for value in array)

    if raise_on_empty and all(np.isnan(value) for value in result):
        raise DomainError(
            "该区间内所有点都无定义",
            hint="请检查自变量范围是否落在函数的定义域内（例如对数要求 x > 0）。",
            detail={"issues": [issue.to_dict() for issue in issues[:5]]},
        )

    return EvaluationResult(values=result, issues=issues, symbolic=str(expression))
