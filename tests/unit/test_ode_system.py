"""IR → 一阶方程组的构造（方案 §7.1）。

这一层是纯代数变形，最容易在「阶数、状态顺序、参数」上出错，
因此单独测，不与数值求解混在一起。
"""

from __future__ import annotations

import numpy as np
import pytest

from mindmath.kernel.errors import UnsupportedEquationError
from mindmath.kernel.expr.ir import build_ir
from mindmath.kernel.expr.parser import parse_equation
from mindmath.kernel.ode.system import build_first_order_system


def _system(text: str, *, params: dict[str, float], **declared: tuple[str, ...]):
    parsed = parse_equation(
        text,
        dependent=declared.get("dependent", ()),
        independent=declared.get("independent", ()),
        parameters=tuple(params),
    )
    ir = build_ir(parsed, raw=text)
    return parsed, ir, build_first_order_system(parsed, ir, params=params)


def test_first_order_has_single_state() -> None:
    _, ir, system = _system("dy/dt = k*y", params={"k": 1.0}, dependent=("y",))
    assert ir.order == 1
    assert system.dimension == 1
    assert system.labels == ("y",)
    assert system.rhs[0] == system.rhs[0]  # 不抛异常即可


def test_second_order_expands_to_two_states() -> None:
    _, ir, system = _system("d2y/dt2 + omega**2 * y = 0", params={"omega": 2.0}, dependent=("y",))
    assert ir.order == 2
    assert system.dimension == 2
    assert system.labels == ("y", "y'")


def test_third_order_expands_to_three_states() -> None:
    _, _, system = _system("d3y/dt3 = -y", params={}, dependent=("y",))
    assert system.dimension == 3
    assert system.labels == ("y", "y'", "y''")


def test_function_matches_symbolic_rhs() -> None:
    """数值函数的输出必须与符号 RHS 在给定点上一致。"""
    _, _, system = _system("d2y/dt2 + omega**2 * y = 0", params={"omega": 2.0}, dependent=("y",))
    # y=1, y'=0 → y'' = -ω²y = -4
    value = system.function(0.0, np.array([1.0, 0.0]))
    assert value[0] == pytest.approx(0.0)  # y' = y1
    assert value[1] == pytest.approx(-4.0)


def test_jacobian_is_correct() -> None:
    """简谐振子的一阶组 Jacobian 应为 [[0,1],[-ω²,0]]。"""
    _, _, system = _system("d2y/dt2 + omega**2 * y = 0", params={"omega": 2.0}, dependent=("y",))
    assert system.jacobian is not None
    matrix = np.asarray(system.jacobian(0.0, np.array([1.0, 0.0])), dtype=float)
    assert matrix == pytest.approx(np.array([[0.0, 1.0], [-4.0, 0.0]]))


def test_system_orders_states_by_dependent_name() -> None:
    _, _, system = _system(
        "dx/dt = sigma*(y-x); dy/dt = x*(rho-z)-y; dz/dt = x*y-beta*z",
        params={"sigma": 10.0, "rho": 28.0, "beta": 8 / 3},
    )
    assert system.labels == ("x", "y", "z")
    assert system.dimension == 3


def test_parameters_are_substituted() -> None:
    _, _, first = _system("dy/dt = -k*y", params={"k": 1.0}, dependent=("y",))
    _, _, second = _system("dy/dt = -k*y", params={"k": 5.0}, dependent=("y",))
    state = np.array([2.0])
    assert first.function(0.0, state)[0] == pytest.approx(-2.0)
    assert second.function(0.0, state)[0] == pytest.approx(-10.0)


def test_missing_parameter_value_reported() -> None:
    """解析时声明了参数、编译时却没给值——必须是明确错误，不能默默当 0。"""
    parsed = parse_equation("dy/dt = -k*y", dependent=("y",), parameters=("k",))
    ir = build_ir(parsed, raw="dy/dt = -k*y")
    with pytest.raises(UnsupportedEquationError) as exc:
        build_first_order_system(parsed, ir, params={})
    assert "参数" in exc.value.message


def test_pde_is_rejected() -> None:
    parsed = parse_equation(
        "du/dt = alpha * d2u/dx2",
        dependent=("u",),
        independent=("x", "t"),
        parameters=("alpha",),
    )
    ir = build_ir(parsed, raw="du/dt = alpha * d2u/dx2")
    with pytest.raises(UnsupportedEquationError) as exc:
        build_first_order_system(parsed, ir, params={"alpha": 1.0})
    assert "偏微分" in exc.value.message


def test_algebraic_is_rejected() -> None:
    parsed = parse_equation("y = a*x", dependent=("y",), independent=("x",), parameters=("a",))
    ir = build_ir(parsed, raw="y = a*x")
    with pytest.raises(UnsupportedEquationError) as exc:
        build_first_order_system(parsed, ir, params={"a": 1.0})
    assert "代数" in exc.value.message


def test_nonlinear_in_highest_derivative_reported() -> None:
    """(y'')² = -y 无法解出唯一的 y''，必须明确拒绝。"""
    parsed = parse_equation("(d2y/dt2)**2 = -y", dependent=("y",))
    ir = build_ir(parsed, raw="(d2y/dt2)**2 = -y")
    with pytest.raises(UnsupportedEquationError):
        build_first_order_system(parsed, ir, params={})


def test_time_dependent_rhs_uses_t() -> None:
    """显式含 t 的方程，数值函数必须真的用到 t。"""
    _, _, system = _system("dy/dt = sin(t)", params={}, dependent=("y",))
    assert system.function(0.0, np.array([0.0]))[0] == pytest.approx(0.0)
    assert system.function(np.pi / 2, np.array([0.0]))[0] == pytest.approx(1.0)
