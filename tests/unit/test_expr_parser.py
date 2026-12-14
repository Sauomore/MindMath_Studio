"""表达式解析与安全求值（方案 §6.2）。

这一组测试对应的是安全边界：**任何能被 ``eval`` 利用的输入都必须在这里被拒绝**。
S-01 的修复是否真的生效，由这些断言回答。
"""

from __future__ import annotations

import pytest

from mindmath.kernel.errors import (
    AmbiguousNotationError,
    ExprTooLargeError,
    IllegalConstructError,
    IllegalFunctionError,
    UnknownSymbolError,
    UnsupportedEquationError,
)
from mindmath.kernel.expr.parser import (
    MAX_NODES,
    normalize_math,
    parse_equation,
    parse_expression,
)


# ── 归一化 ──────────────────────────────────────────────────────
def test_normalizes_dy_dt() -> None:
    normalized = normalize_math("dy/dt = -k*y")
    assert "__deriv__(y, t, 1)" in normalized.text
    assert [d.order for d in normalized.derivatives] == [1]


def test_normalizes_second_order_d2y() -> None:
    normalized = normalize_math("d2y/dt2 + omega**2*y = 0")
    assert "__deriv__(y, t, 2)" in normalized.text


def test_normalizes_unicode_partial() -> None:
    """∂²u/∂x² 是教科书写法，用户会直接粘贴。"""
    normalized = normalize_math("∂u/∂t = alpha * ∂²u/∂x²")
    orders = {(d.dependent, d.independent): d.order for d in normalized.derivatives}
    assert orders[("u", "t")] == 1
    assert orders[("u", "x")] == 2


def test_superscript_treated_as_power() -> None:
    normalized = normalize_math("x² + y²")
    assert "**2" in normalized.text


def test_caret_becomes_power() -> None:
    assert "**" in normalize_math("x^2").text


def test_primes_require_independent_variable() -> None:
    with pytest.raises(AmbiguousNotationError):
        normalize_math("y'' + omega**2 * y = 0")


def test_primes_with_hint_are_accepted() -> None:
    normalized = normalize_math("y'' + omega**2 * y = 0", independent_hint="t")
    assert normalized.assumed_independent == "t"
    assert "__deriv__(y, t, 2)" in normalized.text


def test_inconsistent_derivative_order_rejected() -> None:
    with pytest.raises(UnsupportedEquationError) as exc:
        normalize_math("d2y/dt3")
    assert "阶数" in exc.value.message


def test_empty_expression_rejected() -> None:
    with pytest.raises(UnsupportedEquationError):
        normalize_math("   ")


# ── 安全：白名单 ────────────────────────────────────────────────
@pytest.mark.parametrize(
    "payload",
    [
        "().__class__.__base__.__subclasses__()",
        "x.__class__",
        "x.__class__.__mro__",
        "open(" + repr("x") + ")",
        "__import__(" + repr("os") + ")",
        "lambda: 1",
        "[i for i in range(3)]",
        "{1: 2}",
        "(1, 2)",
        "x if x else 1",
        "x and y",
        "sin(x).real",
    ],
)
def test_dangerous_inputs_are_rejected(payload: str) -> None:
    """这些写法在 ``eval`` 沙箱里是逃逸向量，在这里必须完全不成立。"""
    with pytest.raises((IllegalConstructError, IllegalFunctionError, AmbiguousNotationError)):
        parse_expression(payload, independent=("x",), parameters=("y",))


def test_unknown_function_rejected() -> None:
    with pytest.raises(IllegalFunctionError) as exc:
        parse_expression("gamma(x)", independent=("x",))
    assert "gamma" in exc.value.message


def test_unknown_symbol_rejected() -> None:
    with pytest.raises(UnknownSymbolError) as exc:
        parse_expression("x + zzz", independent=("x",))
    assert "zzz" in exc.value.message


def test_string_literal_rejected() -> None:
    with pytest.raises(IllegalConstructError):
        parse_expression(repr("abc"), independent=("x",))


def test_whitelisted_functions_work() -> None:
    expression, _, _ = parse_expression(
        "sin(x) + cos(x) + exp(x) + log(x) + sqrt(x) + tanh(x)",
        independent=("x",),
    )
    assert expression.free_symbols


def test_abs_and_power_are_allowed() -> None:
    """``abs(x) ** 2`` 是合法数学表达式，不属于攻击面。"""
    expression, _, _ = parse_expression("abs(x) ** 2", independent=("x",))
    assert expression.free_symbols


def test_expression_size_limit() -> None:
    payload = "+".join(["x"] * (MAX_NODES + 10))
    with pytest.raises(ExprTooLargeError):
        parse_expression(payload, independent=("x",))


# ── 方程解析 ────────────────────────────────────────────────────
def test_equation_splits_and_parses() -> None:
    parsed = parse_equation(
        "dy/dt = k * y",
        dependent=("y",),
        independent=("t",),
        parameters=("k",),
    )
    assert len(parsed.equations) == 1
    assert parsed.dependent == ("y",)
    assert parsed.independent == ("t",)
    assert parsed.parameters == ("k",)


def test_system_is_split_by_semicolon() -> None:
    parsed = parse_equation(
        "dx/dt = sigma*(y-x); dy/dt = x*(rho-z)-y; dz/dt = x*y-beta*z",
        parameters=("sigma", "rho", "beta"),
    )
    assert len(parsed.equations) == 3
    assert parsed.dependent == ("x", "y", "z")
    assert parsed.independent == ("t",)


def test_multiple_equals_rejected() -> None:
    with pytest.raises(UnsupportedEquationError):
        parse_equation("y = x = 1")


def test_algebraic_dependent_stays_a_symbol() -> None:
    """``y = f(x)`` 里的 y 必须是普通符号，而不是 y(x)。

    这是 P2 实现中真实踩到过的一个坑：把「声明为因变量」与「出现在导数里」
    混为一谈，会让代数方程变成函数方程。
    """
    parsed = parse_equation(
        "y = a * exp(b * x)",
        dependent=("y",),
        independent=("x",),
        parameters=("a", "b"),
    )
    lhs = parsed.equations[0].lhs
    assert lhs.is_Symbol
    assert lhs.name == "y"
