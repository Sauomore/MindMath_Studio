"""统计量内核。

重点覆盖旧版的两处「静默错误」：
旧 ``app.py:580-581`` 在完美拟合时返回 ``-inf``；``r2`` 在 ``SS_tot=0`` 时返回 0。
新版必须显式抛错，使「无定义」与「值恰好为 0」不可混淆。
"""

from __future__ import annotations

import math

import pytest

from mindmath.kernel.errors import UndefinedStatisticError
from mindmath.kernel.metrics import aic, bic, mean, r2_score, rmse, sse, sst


def test_mean() -> None:
    assert mean([1.0, 2.0, 3.0, 4.0]) == pytest.approx(2.5)


def test_sse_sst_known_values() -> None:
    ys = [1.0, 2.0, 3.0, 4.0]
    pred = [1.0, 2.0, 3.0, 5.0]
    assert sst(ys) == pytest.approx(5.0)
    assert sse(ys, pred) == pytest.approx(1.0)


def test_r2_known_value() -> None:
    # 1 - SSE/SST = 1 - 1/5 = 0.8
    assert r2_score([1, 2, 3, 4], [1, 2, 3, 5]) == pytest.approx(0.8)


def test_r2_perfect_fit_equals_one() -> None:
    ys = [0.3, -1.2, 7.7]
    assert r2_score(ys, ys) == pytest.approx(1.0)


def test_r2_undefined_when_no_variance() -> None:
    with pytest.raises(UndefinedStatisticError) as exc:
        r2_score([2.0, 2.0, 2.0], [2.0, 2.0, 2.5])
    assert exc.value.code == "UNDEFINED_STATISTIC"
    assert "无变异" in exc.value.message
    assert exc.value.hint, "无定义时必须给出可操作的提示"


def test_rmse_known_value() -> None:
    assert rmse([0, 0, 0, 0], [1, -1, 1, -1]) == pytest.approx(1.0)


def test_length_mismatch_rejected() -> None:
    with pytest.raises(UndefinedStatisticError) as exc:
        sse([1.0, 2.0], [1.0])
    assert exc.value.code == "LENGTH_MISMATCH"


def test_empty_input_rejected() -> None:
    with pytest.raises(UndefinedStatisticError):
        sst([])
    with pytest.raises(UndefinedStatisticError):
        mean([])


def test_aic_bic_known_formula() -> None:
    n, sse_value, k = 10, 2.0, 3
    assert aic(n, sse_value, k) == pytest.approx(n * math.log(sse_value / n) + 2 * k)
    assert bic(n, sse_value, k) == pytest.approx(n * math.log(sse_value / n) + k * math.log(n))


def test_aic_requires_explicit_k() -> None:
    """旧版把参数个数硬编码为 2，导致不同复杂度模型的 AIC 不可比。"""
    with pytest.raises(TypeError):
        aic(10, 2.0)  # type: ignore[call-arg]


def test_aic_and_bic_undefined_for_perfect_fit() -> None:
    for fn in (aic, bic):
        with pytest.raises(UndefinedStatisticError) as exc:
            fn(10, 0.0, 2)
        assert exc.value.code == "PERFECT_FIT"


def test_invalid_sample_size() -> None:
    with pytest.raises(UndefinedStatisticError):
        aic(0, 1.0, 1)
    with pytest.raises(UndefinedStatisticError):
        bic(5, 1.0, -1)
