"""ODE 求解的黄金回归：与解析解逐点比较（方案 §11.2、§12.3 退出条件）。

这一组测试是**整个重构的核心证据**。v1.1 的四个错解里有两个是「解错了」：

- B-01：``dy/dt = k*y`` 是增长，v1.1 按衰减模板求解，给出 y 递减的曲线；
- B-03：``y'' + ω²y = 0`` 是无阻尼简谐振动，v1.1 注入了 ζ=0.1 的阻尼，
  振幅随时间衰减。

因此这里不只断言「算得准」，而是断言**解的形状**：增长必须单调上升、
简谐振动一个周期后振幅必须回到原值。这两条断言直接否定了旧版的错误行为。
"""

from __future__ import annotations

import math
from itertools import pairwise

import numpy as np
import pytest

from mindmath.kernel.errors import (
    DomainError,
    NotConvergedError,
    UnknownSymbolError,
    UnsupportedEquationError,
)
from mindmath.kernel.ode.solve import OdeRequest, solve_ode

pytestmark = pytest.mark.golden


def _max_error(series: tuple[float, ...], reference, t: tuple[float, ...]) -> float:
    return max(abs(value - reference(moment)) for value, moment in zip(series, t, strict=True))


# ══════════════════════════════════════════════════════════════
#  B-01：一阶增长不得解成衰减
# ══════════════════════════════════════════════════════════════
def test_b01_growth_matches_analytic_exponential() -> None:
    """dy/dt = k*y, y(0)=1, k=1 → y(t) = e^t。"""
    solution = solve_ode(OdeRequest("dy/dt = k * y", (0.0, 1.0), (1.0,), {"k": 1.0}, points=101))
    y = solution.series("y")
    assert _max_error(y, math.exp, solution.t) < 1e-5
    assert solution.method_used in {"RK45", "DOP853", "LSODA", "BDF", "Radau"}


def test_b01_growth_is_monotonically_increasing() -> None:
    """旧版把增长解成衰减，曲线会单调下降——这条断言直接否定了那个行为。"""
    solution = solve_ode(OdeRequest("dy/dt = k * y", (0.0, 1.0), (1.0,), {"k": 1.0}, points=51))
    y = solution.series("y")
    assert all(later > earlier for earlier, later in pairwise(y)), "解不是单调上升"


def test_b01_growth_endpoint_not_decayed() -> None:
    """y(1) ≈ 2.718。若按衰减解，这里会是 0.37 左右。"""
    solution = solve_ode(OdeRequest("dy/dt = k * y", (0.0, 1.0), (1.0,), {"k": 1.0}, points=11))
    end_value = solution.series("y")[-1]
    assert end_value > 2.7, f"y(1)={end_value}，疑似被当成衰减问题求解"
    assert end_value == pytest.approx(math.e, rel=1e-5)


def test_decay_is_distinct_from_growth() -> None:
    """同一个求解器，符号一改，答案必须跟着变。"""
    growth = solve_ode(OdeRequest("dy/dt = k*y", (0.0, 1.0), (1.0,), {"k": 1.0}, points=11))
    decay = solve_ode(OdeRequest("dy/dt = -k*y", (0.0, 1.0), (1.0,), {"k": 1.0}, points=11))
    assert growth.series("y")[-1] == pytest.approx(math.e, rel=1e-5)
    assert decay.series("y")[-1] == pytest.approx(math.exp(-1.0), rel=1e-5)


# ══════════════════════════════════════════════════════════════
#  B-03：简谐振动不得被注入阻尼
# ══════════════════════════════════════════════════════════════
def test_b03_harmonic_matches_cosine() -> None:
    """y'' + ω²y = 0, y(0)=1, y'(0)=0 → y = cos(ωt)。"""
    omega = 2.0
    span = 2 * math.pi / omega  # 一个完整周期
    solution = solve_ode(
        OdeRequest(
            "d2y/dt2 + omega**2 * y = 0",
            (0.0, span),
            (1.0, 0.0),
            {"omega": omega},
            points=201,
        )
    )
    assert solution.order == 2
    assert solution.labels == ("y", "y'")
    assert _max_error(solution.series("y"), lambda t: math.cos(omega * t), solution.t) < 1e-5


def test_b03_amplitude_is_preserved_over_a_full_period() -> None:
    """旧版注入了 ζ=0.1 的阻尼：一个周期后振幅会掉到约 0.53。

    这里断言振幅保持 1.0，从解的形状上否定「注入阻尼」这个错误。
    """
    omega = 2.0
    span = 2 * math.pi / omega
    solution = solve_ode(
        OdeRequest(
            "d2y/dt2 + omega**2 * y = 0",
            (0.0, span),
            (1.0, 0.0),
            {"omega": omega},
            points=401,
        )
    )
    y = solution.series("y")
    assert y[0] == pytest.approx(1.0, abs=1e-9)
    assert y[-1] == pytest.approx(1.0, abs=1e-4), (
        f"一个周期后 y={y[-1]}，振幅衰减说明解里混进了阻尼项"
    )
    assert max(y) == pytest.approx(1.0, abs=1e-4)
    assert min(y) == pytest.approx(-1.0, abs=1e-4)


def test_b03_velocity_stays_bounded() -> None:
    """无阻尼系统的 y' 振幅应为 ω，而不是被压小。"""
    omega = 2.0
    span = 2 * math.pi / omega
    solution = solve_ode(
        OdeRequest(
            "d2y/dt2 + omega**2 * y = 0",
            (0.0, span),
            (1.0, 0.0),
            {"omega": omega},
            points=401,
        )
    )
    velocity = solution.series("y'")
    assert max(velocity) == pytest.approx(omega, abs=1e-3)


def test_damped_oscillator_matches_analytic_solution() -> None:
    """阻尼情形给出与简谐情形**不同**的答案，说明参数真的起作用。"""
    zeta, omega = 0.1, 2.0
    damped_omega = omega * math.sqrt(1 - zeta**2)

    def reference(t: float) -> float:
        return math.exp(-zeta * omega * t) * (
            math.cos(damped_omega * t) + (zeta * omega / damped_omega) * math.sin(damped_omega * t)
        )

    solution = solve_ode(
        OdeRequest(
            "d2y/dt2 + 2*zeta*omega*dy/dt + omega**2*y = 0",
            (0.0, 3.0),
            (1.0, 0.0),
            {"zeta": zeta, "omega": omega},
            points=301,
        )
    )
    assert _max_error(solution.series("y"), reference, solution.t) < 1e-4
    # 阻尼系统的振幅必须真的衰减
    assert abs(solution.series("y")[-1]) < 0.6


# ══════════════════════════════════════════════════════════════
#  其它解析解基准
# ══════════════════════════════════════════════════════════════
def test_logistic_matches_analytic_solution() -> None:
    rate, capacity, y0 = 1.0, 10.0, 1.0

    def reference(t: float) -> float:
        return capacity / (1 + ((capacity - y0) / y0) * math.exp(-rate * t))

    solution = solve_ode(
        OdeRequest(
            "dy/dt = r*y*(1 - y/K)",
            (0.0, 6.0),
            (y0,),
            {"r": rate, "K": capacity},
            points=121,
        )
    )
    assert solution.labels == ("y",)
    assert _max_error(solution.series("y"), reference, solution.t) < 1e-4
    # t=6 时解析值为 10/(1+9e^-6) ≈ 9.782，趋近容量但尚未饱和
    assert solution.series("y")[-1] > 9.7, "逻辑斯蒂解应趋近承载容量"


def test_harmonic_with_initial_velocity() -> None:
    """y(0)=0, y'(0)=ω → y = sin(ωt)。验证初速度真的被用上。"""
    omega = 3.0
    span = 2 * math.pi / omega
    solution = solve_ode(
        OdeRequest(
            "d2y/dt2 + omega**2 * y = 0",
            (0.0, span),
            (0.0, omega),
            {"omega": omega},
            points=201,
        )
    )
    assert _max_error(solution.series("y"), lambda t: math.sin(omega * t), solution.t) < 1e-5


def test_lorenz_stays_bounded_and_chaotic() -> None:
    """洛伦兹系统：轨迹必须有界，且不会收敛到不动点。"""
    solution = solve_ode(
        OdeRequest(
            "dx/dt = sigma*(y-x); dy/dt = x*(rho-z)-y; dz/dt = x*y-beta*z",
            (0.0, 20.0),
            (1.0, 1.0, 1.0),
            {"sigma": 10.0, "rho": 28.0, "beta": 8 / 3},
            points=801,
        )
    )
    assert solution.dimension == 3
    assert solution.labels == ("x", "y", "z")
    matrix = np.array(solution.y_components)
    assert np.isfinite(matrix).all()
    # 经典参数下 z 的范围大约在 [0, 50]，不应发散
    assert matrix.max() < 100
    # 不是收敛到固定点：末段仍有明显变化
    tail = matrix[:, -100:]
    assert float(np.abs(np.diff(tail, axis=1)).max()) > 1e-3


# ══════════════════════════════════════════════════════════════
#  刚性
# ══════════════════════════════════════════════════════════════
def test_stiff_problem_uses_implicit_method() -> None:
    """λ=-10⁴、区间 1 秒：典型刚性问题，必须自动切到隐式方法。"""
    solution = solve_ode(OdeRequest("dy/dt = -k * y", (0.0, 1.0), (1.0,), {"k": 1.0e4}, points=21))
    assert solution.stiff is True
    assert solution.method_used == "Radau"
    assert any("刚性" in warning for warning in solution.warnings)
    assert abs(solution.series("y")[-1]) < 1e-6


def test_non_stiff_problem_uses_explicit_method() -> None:
    solution = solve_ode(OdeRequest("dy/dt = -k * y", (0.0, 1.0), (1.0,), {"k": 1.0}, points=21))
    assert solution.stiff is False
    assert solution.method_used == "RK45"


def test_explicit_method_on_stiff_problem_is_flagged() -> None:
    """用户强行指定显式方法时不阻止，但必须提示代价。"""
    solution = solve_ode(
        OdeRequest("dy/dt = -k * y", (0.0, 1.0), (1.0,), {"k": 1.0e4}, points=21, method="RK45")
    )
    assert solution.method_used == "RK45"
    assert solution.stiff is True
    assert any("显式" in warning for warning in solution.warnings)


# ══════════════════════════════════════════════════════════════
#  失败必须是结构化错误
# ══════════════════════════════════════════════════════════════
def test_wrong_initial_condition_count_is_rejected() -> None:
    with pytest.raises(DomainError) as exc:
        solve_ode(OdeRequest("d2y/dt2 + y = 0", (0.0, 1.0), (1.0,), {}, points=11))
    assert exc.value.code == "DOMAIN_ERROR"
    assert "初值" in exc.value.message


def test_algebraic_equation_rejected() -> None:
    with pytest.raises(UnsupportedEquationError) as exc:
        solve_ode(
            OdeRequest(
                "y = x**2",
                (0.0, 1.0),
                (1.0,),
                {},
                points=11,
                dependent=("y",),
                independent=("x",),
            )
        )
    assert "代数方程" in exc.value.message


def test_pde_rejected() -> None:
    with pytest.raises(UnsupportedEquationError) as exc:
        solve_ode(
            OdeRequest("du/dt = alpha * d2u/dx2", (0.0, 1.0), (1.0,), {"alpha": 1.0}, points=11)
        )
    assert "偏微分" in exc.value.message


def test_reversed_span_rejected() -> None:
    with pytest.raises(DomainError):
        solve_ode(OdeRequest("dy/dt = -y", (1.0, 0.0), (1.0,), {}, points=11))


def test_undeclared_symbol_reported() -> None:
    """参数必须先声明——``params`` 的键就是声明。未声明时给出明确的符号错误。"""
    with pytest.raises(UnknownSymbolError) as exc:
        solve_ode(OdeRequest("dy/dt = -k*y", (0.0, 1.0), (1.0,), {}, points=11))
    assert "k" in exc.value.message


def test_divergent_solution_is_not_returned_as_success() -> None:
    """dy/dt = y²、y(0)=1 在 t=1 处爆破。不能把半截数据当成功返回。"""
    with pytest.raises(NotConvergedError):
        solve_ode(OdeRequest("dy/dt = y**2", (0.0, 5.0), (1.0,), {}, points=51))
