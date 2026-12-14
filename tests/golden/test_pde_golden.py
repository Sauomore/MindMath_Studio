"""PDE 求解的黄金回归（方案 §7.3、§12.3）。

重点有三：

1. 热传导与解析解逐点比较——证明**离散格式本身是对的**；
2. **B-05**：对流扩散方程的质心必须按 v·t 平移。v1.1 把对流项丢了，
   方程读进来但只解了扩散部分，于是形状对、位置不动；
3. CFL 条件违反时**必须报错**，而不是算出一堆指数放大的噪声。
"""

from __future__ import annotations

import math
from itertools import pairwise

import numpy as np
import pytest

from mindmath.kernel.errors import DomainError, UnsupportedEquationError
from mindmath.kernel.pde.solve import PdeRequest, check_cfl, solve_pde

pytestmark = pytest.mark.golden


def _centroid(x: np.ndarray, u: np.ndarray) -> float:
    total = float(np.sum(u))
    return float(np.sum(x * u)) / total if total else float("nan")


# ══════════════════════════════════════════════════════════════
#  热传导：与解析解比较
# ══════════════════════════════════════════════════════════════
def test_heat_equation_matches_analytic_solution() -> None:
    """u_t = α u_xx，u(x,0)=sin(πx)，两端为 0 → u = e^{-απ²t} sin(πx)。"""
    alpha = 0.1
    end_time = 0.1
    solution = solve_pde(
        PdeRequest(
            expression="du/dt = alpha * d2u/dx2",
            x_span=(0.0, 1.0),
            t_span=(0.0, end_time),
            initial="u = sin(pi * x)",
            nx=51,
            params={"alpha": alpha},
            boundary=(0.0, 0.0),
        )
    )
    x = np.array(solution.x)
    exact = math.exp(-alpha * math.pi**2 * end_time) * np.sin(math.pi * x)
    assert np.abs(np.array(solution.final) - exact).max() < 1e-3


def test_heat_equation_decays_monotonically() -> None:
    """热传导的峰值必须随时间单调下降——符号或格式写错时不会这样。"""
    alpha = 0.1
    solution = solve_pde(
        PdeRequest(
            expression="du/dt = alpha * d2u/dx2",
            x_span=(0.0, 1.0),
            t_span=(0.0, 0.2),
            initial="u = sin(pi * x)",
            nx=41,
            params={"alpha": alpha},
        )
    )
    peaks = [max(frame) for frame in solution.u]
    assert all(later < earlier for earlier, later in pairwise(peaks))


def test_boundary_conditions_are_enforced() -> None:
    solution = solve_pde(
        PdeRequest(
            expression="du/dt = alpha * d2u/dx2",
            x_span=(0.0, 1.0),
            t_span=(0.0, 0.05),
            initial="u = 0.5",
            nx=31,
            params={"alpha": 0.1},
            boundary=(1.0, 2.0),
        )
    )
    for frame in solution.u:
        assert frame[0] == pytest.approx(1.0)
        assert frame[-1] == pytest.approx(2.0)


# ══════════════════════════════════════════════════════════════
#  B-05：对流项不得丢失
# ══════════════════════════════════════════════════════════════
def test_b05_advection_shifts_the_profile() -> None:
    """u_t = D u_xx - v u_x：高斯峰必须按 v·t 平移。"""
    speed, end_time = 1.0, 0.3
    solution = solve_pde(
        PdeRequest(
            expression="du/dt = D * d2u/dx2 - v * du/dx",
            x_span=(0.0, 2.0),
            t_span=(0.0, end_time),
            initial="u = exp(-((x - 0.5)**2) / (2 * 0.05**2))",
            nx=401,
            params={"D": 0.001, "v": speed},
            boundary=(0.0, 0.0),
        )
    )
    x = np.array(solution.x)
    start = _centroid(x, np.exp(-(((x - 0.5) ** 2) / (2 * 0.05**2))))
    finish = _centroid(x, np.array(solution.final))
    assert finish - start == pytest.approx(speed * end_time, abs=2e-2), (
        "质心没有按 v·t 平移，说明对流项被丢掉了"
    )


def test_diffusion_alone_does_not_shift_the_profile() -> None:
    """对照组：去掉对流项后质心必须留在原处。

    这条断言让上一条有意义——平移只能来自对流项，不能来自边界或数值误差。
    """
    solution = solve_pde(
        PdeRequest(
            expression="du/dt = D * d2u/dx2",
            x_span=(0.0, 2.0),
            t_span=(0.0, 0.3),
            initial="u = exp(-((x - 0.5)**2) / (2 * 0.05**2))",
            nx=401,
            params={"D": 0.001},
            boundary=(0.0, 0.0),
        )
    )
    x = np.array(solution.x)
    finish = _centroid(x, np.array(solution.final))
    assert finish == pytest.approx(0.5, abs=5e-3)


def test_advection_speed_sign_changes_direction_of_motion() -> None:
    """v 的符号决定平移方向——系数真的被用上了。"""

    def run(speed: float) -> float:
        solution = solve_pde(
            PdeRequest(
                expression="du/dt = D * d2u/dx2 - v * du/dx",
                x_span=(0.0, 2.0),
                t_span=(0.0, 0.2),
                initial="u = exp(-((x - 1.0)**2) / (2 * 0.05**2))",
                nx=401,
                params={"D": 0.001, "v": speed},
                boundary=(0.0, 0.0),
            )
        )
        x = np.array(solution.x)
        return _centroid(x, np.array(solution.final)) - 1.0

    assert run(1.0) > 0.1
    assert run(-1.0) < -0.1


def test_reaction_diffusion_grows_when_rate_positive() -> None:
    """u_t = r*u*(1-u/K)：小初值应当增长。"""
    solution = solve_pde(
        PdeRequest(
            expression="du/dt = r * u * (1 - u / K) + D * d2u/dx2",
            x_span=(0.0, 1.0),
            t_span=(0.0, 0.5),
            initial="u = 0.1",
            nx=41,
            params={"r": 1.0, "K": 1.0, "D": 0.01},
        )
    )
    assert max(solution.final) > 0.15


# ══════════════════════════════════════════════════════════════
#  CFL
# ══════════════════════════════════════════════════════════════
def test_cfl_helper_computes_both_ratios() -> None:
    ratios = check_cfl(dt=0.01, dx=0.1, diffusion=0.5, advection=2.0)
    assert ratios["lambda"] == pytest.approx(0.5)
    assert ratios["courant"] == pytest.approx(0.2)


def test_diffusion_cfl_violation_is_rejected() -> None:
    """λ = D·dt/dx² > 0.5 时必须报错，而不是算出发散的噪声。"""
    with pytest.raises(DomainError) as exc:
        solve_pde(
            PdeRequest(
                expression="du/dt = alpha * d2u/dx2",
                x_span=(0.0, 1.0),
                t_span=(0.0, 1.0),
                initial="u = sin(pi * x)",
                nx=51,
                dt=1.0,
                params={"alpha": 1.0},
            )
        )
    assert "扩散" in exc.value.message
    assert exc.value.detail["limit"] == 0.5
    assert exc.value.detail["suggested_dt"] is not None


def test_advection_cfl_violation_is_rejected() -> None:
    with pytest.raises(DomainError) as exc:
        solve_pde(
            PdeRequest(
                expression="du/dt = D * d2u/dx2 - v * du/dx",
                x_span=(0.0, 1.0),
                t_span=(0.0, 0.1),
                initial="u = exp(-((x - 0.5)**2))",
                nx=101,
                dt=0.5,
                params={"D": 1e-6, "v": 1.0},
            )
        )
    assert "对流" in exc.value.message or "扩散" in exc.value.message


def test_automatic_step_respects_cfl() -> None:
    """不指定 dt 时，自动选出的步长必须满足稳定性条件。"""
    solution = solve_pde(
        PdeRequest(
            expression="du/dt = alpha * d2u/dx2",
            x_span=(0.0, 1.0),
            t_span=(0.0, 0.1),
            initial="u = sin(pi * x)",
            nx=51,
            params={"alpha": 1.0},
        )
    )
    assert solution.cfl["lambda"] <= 0.5


# ══════════════════════════════════════════════════════════════
#  输入校验
# ══════════════════════════════════════════════════════════════
def test_ode_is_rejected_by_pde_solver() -> None:
    with pytest.raises(UnsupportedEquationError) as exc:
        solve_pde(
            PdeRequest(
                expression="dy/dt = -k*y",
                x_span=(0.0, 1.0),
                t_span=(0.0, 1.0),
                initial="u = 0",
                params={"k": 1.0},
            )
        )
    assert "偏微分" in exc.value.message


def test_wave_equation_is_reported_as_unsupported() -> None:
    """二阶时间导数尚未支持，必须明确说明而不是算出错的数。"""
    with pytest.raises(UnsupportedEquationError):
        solve_pde(
            PdeRequest(
                expression="d2u/dt2 = c**2 * d2u/dx2",
                x_span=(0.0, 1.0),
                t_span=(0.0, 1.0),
                initial="u = sin(pi * x)",
                params={"c": 1.0},
            )
        )


def test_reversed_spans_are_rejected() -> None:
    with pytest.raises(DomainError):
        solve_pde(
            PdeRequest(
                expression="du/dt = alpha * d2u/dx2",
                x_span=(1.0, 0.0),
                t_span=(0.0, 1.0),
                initial="u = 0",
                params={"alpha": 1.0},
            )
        )


def test_grid_size_is_validated() -> None:
    with pytest.raises(DomainError):
        solve_pde(
            PdeRequest(
                expression="du/dt = alpha * d2u/dx2",
                x_span=(0.0, 1.0),
                t_span=(0.0, 1.0),
                initial="u = 0",
                nx=2,
                params={"alpha": 1.0},
            )
        )


def test_snapshots_are_limited() -> None:
    solution = solve_pde(
        PdeRequest(
            expression="du/dt = alpha * d2u/dx2",
            x_span=(0.0, 1.0),
            t_span=(0.0, 0.1),
            initial="u = sin(pi * x)",
            nx=31,
            params={"alpha": 0.1},
            snapshots=5,
        )
    )
    assert len(solution.u) == len(solution.t)
    assert len(solution.u) <= 6
