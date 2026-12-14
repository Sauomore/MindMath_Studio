"""safe_eval 的边界分支：常量表达式、诊断去重、全无定义时的报错。"""

from __future__ import annotations

import numpy as np
import pytest
import sympy as sp

from mindmath.kernel.errors import DomainError
from mindmath.kernel.expr.safe_eval import (
    compile_function,
    domain_issues,
    evaluate_over,
)


def test_compile_returns_constant_callable_when_fully_substituted() -> None:
    x = sp.Symbol("x")
    a = sp.Symbol("a")
    function = compile_function(a * x, (x,), substitutions={a: 3.0})
    assert float(function(2.0)) == pytest.approx(6.0)


def test_compile_drops_substituted_symbols() -> None:
    a = sp.Symbol("a")
    # 全代入后没有自由符号，函数应为零参数
    function = compile_function(a, (), substitutions={a: 5.0})
    assert float(function()) == pytest.approx(5.0)


def test_constant_expression_is_broadcast_over_grid() -> None:
    x = sp.Symbol("x")
    grid = np.array([1.0, 2.0, 3.0])
    result = evaluate_over(sp.Integer(7), x, grid)
    assert result.values == pytest.approx((7.0, 7.0, 7.0))


def test_scalar_result_is_broadcast() -> None:
    x = sp.Symbol("x")
    grid = np.array([1.0, 2.0])
    result = evaluate_over(x * 0 + 3, x, grid)
    assert result.values == pytest.approx((3.0, 3.0))


def test_raise_on_empty_when_everything_undefined() -> None:
    x = sp.Symbol("x")
    grid = np.array([-2.0, -1.0])
    with pytest.raises(DomainError) as exc:
        evaluate_over(sp.log(x), x, grid, raise_on_empty=True)
    assert "无定义" in exc.value.message


def test_no_raise_when_partially_defined() -> None:
    x = sp.Symbol("x")
    grid = np.array([-1.0, 1.0])
    result = evaluate_over(sp.log(x), x, grid, raise_on_empty=True)
    assert result.finite_count == 1


def test_domain_issues_empty_when_safe() -> None:
    x = sp.Symbol("x")
    grid = np.array([1.0, 2.0])
    assert domain_issues(sp.sin(x), x, grid) == ()


def test_as_float_handles_unconvertible() -> None:
    from mindmath.kernel.expr.safe_eval import _as_float

    assert np.isnan(_as_float(object()))
    assert np.isnan(_as_float(float("inf")))
    assert _as_float(3) == pytest.approx(3.0)
