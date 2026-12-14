"""拟合统计量。

P0 期以纯 Python 实现（不引入 numpy），数值语义与后续向量化版本保持一致。

与旧版的关键差异（见方案 §2.2、§6.11）：

- ``R²`` 在 ``SS_tot == 0`` 时**抛错**而不是返回 0；
- ``AIC`` / ``BIC`` 在 ``SSE == 0`` 时**抛错**而不是返回 ``-inf``；
- 参数个数 ``k`` 必须显式给出，不再硬编码为 2。
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from mindmath.kernel.errors import UndefinedStatisticError

__all__ = ["aic", "bic", "mean", "r2_score", "rmse", "sse", "sst"]


def _as_float_list(values: Sequence[float]) -> list[float]:
    return [float(v) for v in values]


def mean(values: Sequence[float]) -> float:
    if not values:
        raise UndefinedStatisticError("均值需要至少一个样本", code="EMPTY_INPUT")
    return math.fsum(values) / len(values)


def sse(y_true: Sequence[float], y_pred: Sequence[float]) -> float:
    """残差平方和。"""
    t = _as_float_list(y_true)
    p = _as_float_list(y_pred)
    if len(t) != len(p):
        raise UndefinedStatisticError(
            "真实值与预测值长度不一致",
            code="LENGTH_MISMATCH",
            detail={"len_true": len(t), "len_pred": len(p)},
        )
    if not t:
        raise UndefinedStatisticError("样本为空", code="EMPTY_INPUT")
    return math.fsum((a - b) ** 2 for a, b in zip(t, p, strict=True))


def sst(y_true: Sequence[float]) -> float:
    """总离差平方和。"""
    t = _as_float_list(y_true)
    if not t:
        raise UndefinedStatisticError("样本为空", code="EMPTY_INPUT")
    mu = mean(t)
    return math.fsum((a - mu) ** 2 for a in t)


def r2_score(y_true: Sequence[float], y_pred: Sequence[float]) -> float:
    """决定系数 R²。

    当 ``SS_tot == 0``（所有真实值相同）时 R² 无定义，抛 :class:`UndefinedStatisticError`。
    """
    total = sst(y_true)
    if total == 0.0:
        raise UndefinedStatisticError(
            "真实值无变异（SS_tot = 0），R² 无定义",
            hint="若所有观测值相同，R² 不适用；请改用 RMSE 或检查数据是否被筛选成单一取值。",
            detail={"ss_tot": total},
        )
    return 1.0 - sse(y_true, y_pred) / total


def rmse(y_true: Sequence[float], y_pred: Sequence[float]) -> float:
    """均方根误差。"""
    n = len(y_true)
    if n == 0:
        raise UndefinedStatisticError("样本为空", code="EMPTY_INPUT")
    return math.sqrt(sse(y_true, y_pred) / n)


def aic(n: int, residual_sse: float, k: int) -> float:
    """赤池信息量准则 ``n·ln(SSE/n) + 2k``。

    ``k`` 为参数个数（含截距），必须由调用方显式给出。
    """
    _validate_info_inputs(n, residual_sse, k)
    return n * math.log(residual_sse / n) + 2 * k


def bic(n: int, residual_sse: float, k: int) -> float:
    """贝叶斯信息量准则 ``n·ln(SSE/n) + k·ln(n)``。"""
    _validate_info_inputs(n, residual_sse, k)
    return n * math.log(residual_sse / n) + k * math.log(n)


def _validate_info_inputs(n: int, residual_sse: float, k: int) -> None:
    if n <= 0:
        raise UndefinedStatisticError("样本数必须为正", detail={"n": n})
    if k < 0:
        raise UndefinedStatisticError("参数个数不能为负", detail={"k": k})
    if residual_sse <= 0.0:
        raise UndefinedStatisticError(
            "残差平方和为 0（完美拟合），AIC/BIC 无定义",
            code="PERFECT_FIT",
            hint="完美拟合时信息准则为负无穷，无法比较模型；请检查是否存在数据泄漏或过拟合。",
            detail={"sse": residual_sse, "n": n, "k": k},
        )
