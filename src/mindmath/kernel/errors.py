"""内核异常。

继承 ``MindMathError`` 以便 API 层统一映射，但本模块自身不 import 任何 IO 库。
"""

from __future__ import annotations

from typing import Any

from mindmath.errors import MindMathError, ValidationFailedError

__all__ = [
    "DomainError",
    "KernelError",
    "NotConvergedError",
    "UndefinedStatisticError",
    "UnsupportedEquationError",
]


class KernelError(MindMathError):
    """内核错误的基类。"""


class UndefinedStatisticError(KernelError):
    """统计量在当前数据上无定义（例如 ``SS_tot = 0`` 时的 R²）。

    旧版在此处返回 ``-inf`` 或 0（``app.py:580-581``），使「模型完美拟合」
    与「数据无变异」两种完全不同的情形难以区分。新版显式报错，由其调用方
    决定降级为告警还是拒绝。
    """

    code = "UNDEFINED_STATISTIC"
    http_status = 422


class DomainError(KernelError):
    """数学定义域错误（如对非正数取对数）。"""

    code = "DOMAIN_ERROR"
    http_status = 422


class NotConvergedError(KernelError):
    code = "NOT_CONVERGED"
    http_status = 500


class UnsupportedEquationError(ValidationFailedError):
    code = "UNSUPPORTED_EQUATION"

    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(message, **kwargs)
