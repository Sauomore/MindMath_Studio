"""拟合的黄金回归（方案 §11.2、§12.4）。

覆盖两类证据：

1. **参数可辨识**：从带噪声的数据里把真值恢复出来（含标准误覆盖真值）；
2. **B-02 / B-06**：R² 在 ``SS_tot = 0`` 时、AIC 在完美拟合时都无定义。
   v1.1 分别返回 0 与 ``-inf``，让「数据无变异」和「模型完美」看起来像正常结果。
   这里要求它们是 ``None`` 并把原因写进 warnings。
"""

from __future__ import annotations

import numpy as np
import pytest

from mindmath.kernel.errors import DomainError, NotConvergedError, UndefinedStatisticError
from mindmath.kernel.fitting.solve import FitRequest, fit_model

pytestmark = pytest.mark.golden


@pytest.fixture
def rng() -> np.random.Generator:
    return np.random.default_rng(20241214)


def test_exponential_parameters_are_recovered(rng: np.random.Generator) -> None:
    x = np.linspace(0.0, 4.0, 80)
    truth = {"a": 2.5, "b": 0.7}
    y = truth["a"] * np.exp(-truth["b"] * x) + rng.normal(0.0, 0.01, x.size)

    result = fit_model(FitRequest(model="y = a * exp(-b * x)", x=x, y=y))
    assert [estimate.name for estimate in result.params] == ["a", "b"]
    assert result.parameter("a").value == pytest.approx(truth["a"], rel=0.02)
    assert result.parameter("b").value == pytest.approx(truth["b"], rel=0.02)
    assert result.r2 is not None and result.r2 > 0.999


def test_standard_error_brackets_truth(rng: np.random.Generator) -> None:
    """真值应落在估计值的 3 倍标准误内——这是参数标准误不写错的直接证据。"""
    x = np.linspace(0.0, 5.0, 200)
    y = 3.0 * x + 1.5 + rng.normal(0.0, 0.2, x.size)

    result = fit_model(FitRequest(model="y = m * x + c", x=x, y=y))
    for name, truth in (("m", 3.0), ("c", 1.5)):
        estimate = result.parameter(name)
        assert estimate.standard_error is not None
        assert abs(estimate.value - truth) <= 3.0 * estimate.standard_error


def test_linear_fit_matches_numpy_polyfit(rng: np.random.Generator) -> None:
    """与 numpy 的独立实现交叉验证，避免「自己算自己」。"""
    x = np.linspace(-2.0, 2.0, 50)
    y = 1.25 * x - 0.75 + rng.normal(0.0, 0.05, x.size)

    result = fit_model(FitRequest(model="y = m * x + c", x=x, y=y))
    slope, intercept = np.polyfit(x, y, 1)
    assert result.parameter("m").value == pytest.approx(slope, rel=1e-6)
    assert result.parameter("c").value == pytest.approx(intercept, rel=1e-6)


def test_predictions_reproduce_the_model(rng: np.random.Generator) -> None:
    x = np.linspace(0.0, 3.0, 40)
    y = 1.5 * x**2 + 0.2
    result = fit_model(FitRequest(model="y = a * x**2 + b", x=x, y=y))
    assert np.asarray(result.predictions) == pytest.approx(y, rel=1e-6)


# ══════════════════════════════════════════════════════════════
#  B-02：SS_tot = 0 时 R² 无定义
# ══════════════════════════════════════════════════════════════
def test_b02_constant_y_has_no_r2() -> None:
    """所有观测值相同 → SS_tot = 0 → R² 无定义，返回 None 而不是 0。"""
    x = np.linspace(0.0, 1.0, 20)
    y = np.full(x.size, 3.0)

    result = fit_model(FitRequest(model="y = c", x=x, y=y))
    assert result.r2 is None
    assert any("R² 无定义" in warning for warning in result.warnings)
    assert result.r2 != 0.0, "不能把无定义退回成 0"


def test_metrics_level_guard_still_holds() -> None:
    """内核层同样要拒绝，而不是只有拟合层兜着。"""
    from mindmath.kernel.metrics import r2_score

    with pytest.raises(UndefinedStatisticError):
        r2_score([2.0, 2.0, 2.0], [2.0, 2.0, 2.0])


# ══════════════════════════════════════════════════════════════
#  B-06：完美拟合时 AIC 无定义
# ══════════════════════════════════════════════════════════════
def test_b06_perfect_fit_has_no_aic() -> None:
    """残差恰好为 0 → AIC 为负无穷 → 返回 None 并说明原因。"""
    x = np.linspace(0.0, 2.0, 30)
    y = 2.0 * x + 1.0

    result = fit_model(FitRequest(model="y = m * x + c", x=x, y=y))
    assert result.r2 == pytest.approx(1.0)
    assert result.aic is None
    assert result.bic is None
    assert any("AIC/BIC 无定义" in warning for warning in result.warnings)


def test_aic_is_finite_when_there_is_noise(rng: np.random.Generator) -> None:
    """有噪声时 AIC 必须正常给出——避免上面那条断言把功能关掉。"""
    x = np.linspace(0.0, 2.0, 30)
    y = 2.0 * x + 1.0 + rng.normal(0.0, 0.01, x.size)
    result = fit_model(FitRequest(model="y = m * x + c", x=x, y=y))
    assert result.aic is not None
    assert np.isfinite(result.aic)


# ══════════════════════════════════════════════════════════════
#  参数推断与边界
# ══════════════════════════════════════════════════════════════
def test_parameters_are_inferred_from_the_model() -> None:
    x = np.linspace(0.0, 1.0, 20)
    y = 2.0 * np.sin(3.0 * x)
    result = fit_model(FitRequest(model="y = A * sin(w * x)", x=x, y=y))
    assert [estimate.name for estimate in result.params] == ["A", "w"]
    assert result.parameter("A").value == pytest.approx(2.0, rel=1e-4)
    assert result.parameter("w").value == pytest.approx(3.0, rel=1e-4)


def test_explicit_parameter_order_wins() -> None:
    """显式给出参数顺序时，结果标签必须跟着走，不能错位。"""
    x = np.linspace(0.0, 1.0, 20)
    y = 2.0 * x + 5.0
    result = fit_model(FitRequest(model="y = m * x + c", x=x, y=y, params=("c", "m")))
    assert [estimate.name for estimate in result.params] == ["c", "m"]
    assert result.parameter("m").value == pytest.approx(2.0)
    assert result.parameter("c").value == pytest.approx(5.0)


def test_bounds_are_respected(rng: np.random.Generator) -> None:
    x = np.linspace(0.0, 1.0, 40)
    y = 3.0 * x + rng.normal(0.0, 0.01, x.size)
    result = fit_model(
        FitRequest(
            model="y = m * x",
            x=x,
            y=y,
            bounds={"m": (0.0, 2.0)},
        )
    )
    assert 0.0 <= result.parameter("m").value <= 2.0


def test_initial_guess_outside_bounds_is_rejected() -> None:
    with pytest.raises(DomainError):
        fit_model(
            FitRequest(
                model="y = m * x",
                x=[1.0, 2.0, 3.0],
                y=[1.0, 2.0, 3.0],
                p0={"m": 10.0},
                bounds={"m": (0.0, 1.0)},
            )
        )


# ══════════════════════════════════════════════════════════════
#  输入校验与失败
# ══════════════════════════════════════════════════════════════
def test_length_mismatch_is_rejected() -> None:
    with pytest.raises(DomainError):
        fit_model(FitRequest(model="y = m * x", x=[1.0, 2.0, 3.0], y=[1.0, 2.0]))


def test_too_few_points_is_rejected() -> None:
    with pytest.raises(DomainError):
        fit_model(FitRequest(model="y = m * x", x=[1.0, 2.0], y=[1.0, 2.0]))


def test_non_finite_data_is_rejected() -> None:
    with pytest.raises(DomainError):
        fit_model(FitRequest(model="y = m * x", x=[1.0, 2.0, float("nan")], y=[1.0, 2.0, 3.0]))


def test_ode_model_is_rejected() -> None:
    with pytest.raises(DomainError) as exc:
        fit_model(
            FitRequest(
                model="dy/dt = -k * y",
                x=[1.0, 2.0, 3.0],
                y=[1.0, 2.0, 3.0],
                dependent=("y",),
                independent=("t",),
            )
        )
    assert "代数" in exc.value.message


def test_implicit_model_is_rejected() -> None:
    with pytest.raises(DomainError) as exc:
        fit_model(FitRequest(model="a * x + b * y = 1", x=[1.0, 2.0, 3.0], y=[1.0, 2.0, 3.0]))
    assert "显式" in exc.value.message


def test_model_undefined_on_the_data_is_rejected() -> None:
    """模型在数据区间无定义（log 遇到 x≤0）时不能把 -inf 当拟合结果返回。"""
    x = np.linspace(0.0, 1.0, 30)
    y = np.linspace(0.0, 1.0, 30)
    with pytest.raises(NotConvergedError):
        fit_model(FitRequest(model="y = a * log(x) + b", x=x, y=y))


def test_poor_model_fit_is_reported_through_r2() -> None:
    """模型选错时不报错（数学上仍有最优参数），但 R² 必须明显偏低。

    这是「拟合永远成功」与「拟合有意义」之间的区别：界面靠 R² 告诉用户模型不合适。
    """
    x = np.linspace(0.0, 1.0, 40)
    y = np.exp(50.0 * x)
    result = fit_model(FitRequest(model="y = c", x=x, y=y))
    assert result.r2 is not None
    assert result.r2 < 0.5
