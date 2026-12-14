"""ODE 事件检测（方案 §7.2）。

事件的价值在于「不要去扫网格找穿越点」：网格点是抽样出来的，真正的穿越时刻
几乎总是落在两点之间。这里交给求解器在内部步上定位，精度由容差决定。
"""

from __future__ import annotations

import math

import pytest

from mindmath.kernel.errors import UnsupportedEquationError
from mindmath.kernel.ode.solve import OdeRequest, solve_ode


def test_growth_crosses_threshold_at_log_two() -> None:
    """y = e^t 穿越 y=2 的时刻是 ln2。"""
    solution = solve_ode(
        OdeRequest(
            "dy/dt = k * y",
            (0.0, 1.0),
            (1.0,),
            {"k": 1.0},
            points=11,
            events=({"expression": "y - 2", "direction": 1},),
        )
    )
    assert len(solution.events) == 1
    hit = solution.events[0]
    assert hit.time == pytest.approx(math.log(2.0), abs=1e-6)
    assert hit.state[0] == pytest.approx(2.0, abs=1e-6)
    assert hit.label == "y - 2"


def test_event_time_is_not_limited_by_output_grid() -> None:
    """网格只有 3 个点时，事件时刻仍然精确——它来自求解器内部步，不是网格。"""
    coarse = solve_ode(
        OdeRequest(
            "dy/dt = k * y",
            (0.0, 1.0),
            (1.0,),
            {"k": 1.0},
            points=3,
            events=({"expression": "y - 2", "direction": 1},),
        )
    )
    assert coarse.events[0].time == pytest.approx(math.log(2.0), abs=1e-6)


def test_direction_filters_crossings() -> None:
    """简谐振子在 [0, 3.2] 内只有 π/2 一处由正到负的零点。"""
    rising = solve_ode(
        OdeRequest(
            "d2y/dt2 + omega**2 * y = 0",
            (0.0, 3.2),
            (1.0, 0.0),
            {"omega": 1.0},
            points=41,
            events=({"expression": "y", "direction": 1},),
        )
    )
    falling = solve_ode(
        OdeRequest(
            "d2y/dt2 + omega**2 * y = 0",
            (0.0, 3.2),
            (1.0, 0.0),
            {"omega": 1.0},
            points=41,
            events=({"expression": "y", "direction": -1},),
        )
    )
    both = solve_ode(
        OdeRequest(
            "d2y/dt2 + omega**2 * y = 0",
            (0.0, 3.2),
            (1.0, 0.0),
            {"omega": 1.0},
            points=41,
            events=({"expression": "y", "direction": 0},),
        )
    )
    assert rising.events == ()
    assert len(falling.events) == 1
    assert falling.events[0].time == pytest.approx(math.pi / 2, abs=1e-5)
    assert len(both.events) == 1


def test_derivative_can_trigger_events() -> None:
    """y = cos(t) 的速度 y' 在 t=π 处穿越零点。"""
    solution = solve_ode(
        OdeRequest(
            "d2y/dt2 + y = 0",
            (0.0, 4.0),
            (1.0, 0.0),
            {},
            points=41,
            events=({"expression": "dy/dt", "direction": 0},),
        )
    )
    times = [hit.time for hit in solution.events]
    assert times, "速度穿越零点未被检测到"
    # t=0 时 y'(0)=0 本身就是一个零点，所以这里断言 π 在结果里而不是只看首个
    assert any(abs(moment - math.pi) < 1e-4 for moment in times)


def test_multiple_events_are_all_reported_and_sorted() -> None:
    solution = solve_ode(
        OdeRequest(
            "dy/dt = k * y",
            (0.0, 2.0),
            (1.0,),
            {"k": 1.0},
            points=21,
            events=(
                {"expression": "y - 2", "direction": 1},
                {"expression": "y - 4", "direction": 1},
            ),
        )
    )
    times = [hit.time for hit in solution.events]
    assert len(times) == 2
    assert times == sorted(times)
    assert times[0] == pytest.approx(math.log(2.0), abs=1e-6)
    assert times[1] == pytest.approx(math.log(4.0), abs=1e-6)


def test_event_without_crossing_returns_empty() -> None:
    solution = solve_ode(
        OdeRequest(
            "dy/dt = k * y",
            (0.0, 1.0),
            (1.0,),
            {"k": 1.0},
            points=21,
            events=({"expression": "y - 100", "direction": 1},),
        )
    )
    assert solution.events == ()


def test_empty_event_expression_is_rejected() -> None:
    with pytest.raises(UnsupportedEquationError):
        solve_ode(
            OdeRequest(
                "dy/dt = -y",
                (0.0, 1.0),
                (1.0,),
                {},
                points=11,
                events=({"expression": "   "},),
            )
        )


def test_invalid_direction_is_rejected() -> None:
    with pytest.raises(UnsupportedEquationError):
        solve_ode(
            OdeRequest(
                "dy/dt = -y",
                (0.0, 1.0),
                (1.0,),
                {},
                points=11,
                events=({"expression": "y", "direction": 5},),
            )
        )


def test_event_referencing_unknown_derivative_is_rejected() -> None:
    """一阶方程里没有 y''，引用它必须报错而不是静默为 0。"""
    with pytest.raises(UnsupportedEquationError):
        solve_ode(
            OdeRequest(
                "dy/dt = -y",
                (0.0, 1.0),
                (1.0,),
                {},
                points=11,
                events=({"expression": "d2y/dt2"},),
            )
        )


def test_event_threshold_can_be_a_parameter() -> None:
    """阈值写在参数里，事件表达式要能引用它。"""
    solution = solve_ode(
        OdeRequest(
            "dy/dt = -k * y",
            (0.0, 5.0),
            (1.0,),
            {"k": 1.0, "level": 0.5},
            points=21,
            events=({"expression": "y - level", "direction": -1},),
        )
    )
    assert len(solution.events) == 1
    # e^{-t} = 0.5 → t = ln2
    assert solution.events[0].time == pytest.approx(math.log(2.0), abs=1e-5)
