"""代数求值与定义域诊断（方案 §6.4、§11.2）。

重点不是「算出了数」，而是：**无定义的点会被指出来，而不是变成一片 nan**。
旧版用裸 ``except`` 把一切错误压成 nan（R-04），用户无法区分
「公式在 x<0 无定义」与「函数名拼错」。
"""

from __future__ import annotations

import math

import pytest

from mindmath.kernel.algebra.curve import MAX_STEPS, evaluate_curve
from mindmath.kernel.errors import DomainError, UnsupportedEquationError


def test_exponential_curve_matches_reference() -> None:
    curve = evaluate_curve(
        "y = a * exp(b * x)", x_min=0.0, x_max=2.0, steps=5, params={"a": 2.0, "b": 0.5}
    )
    expected = [2.0 * math.exp(0.5 * x) for x in (0.0, 0.5, 1.0, 1.5, 2.0)]
    assert curve.y == pytest.approx(expected)
    assert curve.finite_count == 5


def test_linear_curve_is_exact() -> None:
    curve = evaluate_curve(
        "y = a * x + b", x_min=-1.0, x_max=1.0, steps=3, params={"a": 2.0, "b": 1.0}
    )
    assert curve.y == pytest.approx((-1.0, 1.0, 3.0))


def test_log_domain_is_diagnosed() -> None:
    curve = evaluate_curve("y = log(x)", x_min=-1.0, x_max=1.0, steps=5, params={})
    assert curve.issues, "对数在 x<=0 处必须给出定义域诊断"
    assert {issue.reason for issue in curve.issues} == {"log_domain"}
    non_finite = [value for value in curve.y if math.isnan(value)]
    assert len(non_finite) == 3, "网格前三个点（-1, -0.5, 0）应无定义"
    assert any("无定义" in warning for warning in curve.warnings)


def test_sqrt_domain_is_diagnosed() -> None:
    curve = evaluate_curve("y = sqrt(x)", x_min=-1.0, x_max=1.0, steps=5, params={})
    assert {issue.reason for issue in curve.issues} == {"sqrt_domain"}


def test_division_by_zero_is_diagnosed() -> None:
    curve = evaluate_curve("y = k / x", x_min=-1.0, x_max=1.0, steps=5, params={"k": 1.0})
    assert {issue.reason for issue in curve.issues} == {"div_zero"}


def test_curve_is_finite_when_domain_is_safe() -> None:
    curve = evaluate_curve("y = k / x", x_min=1.0, x_max=2.0, steps=5, params={"k": 1.0})
    assert curve.finite_count == 5
    assert curve.issues == ()


def test_latex_is_generated() -> None:
    curve = evaluate_curve(
        "y = a * x**2 + b", x_min=0.0, x_max=1.0, steps=3, params={"a": 1.0, "b": 0.0}
    )
    assert "x^{2}" in curve.latex


def test_reversed_range_rejected() -> None:
    with pytest.raises(DomainError):
        evaluate_curve("y = x", x_min=1.0, x_max=0.0)


def test_steps_bounds_enforced() -> None:
    with pytest.raises(DomainError):
        evaluate_curve("y = x", steps=1)
    with pytest.raises(DomainError):
        evaluate_curve("y = x", steps=MAX_STEPS + 1)


def test_non_finite_range_rejected() -> None:
    with pytest.raises(DomainError):
        evaluate_curve("y = x", x_min=float("nan"), x_max=1.0)


def test_ode_cannot_be_evaluated_as_curve() -> None:
    with pytest.raises(UnsupportedEquationError):
        evaluate_curve("dy/dt = k * y", params={"k": 1.0}, dependent=("y",), independent=("t",))


def test_implicit_equation_reported() -> None:
    """隐式方程在 P2 尚未支持，必须明确报错而不是算出错的数。"""
    with pytest.raises(UnsupportedEquationError) as exc:
        evaluate_curve("x**2 + y**2 = 1", dependent=("y",), independent=("x",))
    assert "显式" in exc.value.message


def test_parameters_are_substituted() -> None:
    first = evaluate_curve("y = a * x", params={"a": 1.0}, x_min=1.0, x_max=1.1, steps=2)
    second = evaluate_curve("y = a * x", params={"a": 3.0}, x_min=1.0, x_max=1.1, steps=2)
    assert second.y[0] == pytest.approx(first.y[0] * 3.0)
