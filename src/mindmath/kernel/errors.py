"""内核异常。

继承 ``MindMathError`` 以便 API 层统一映射，但本模块自身不 import 任何 IO 库。
"""

from __future__ import annotations

from typing import Any

from mindmath.errors import MindMathError, ValidationFailedError

__all__ = [
    "AmbiguousNotationError",
    "DomainError",
    "ExprTooLargeError",
    "IllegalConstructError",
    "IllegalFunctionError",
    "KernelError",
    "NotConvergedError",
    "UndefinedStatisticError",
    "UnknownSymbolError",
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


# ── 表达式解析相关（§6.2）─────────────────────────────────────
class ExprTooLargeError(ValidationFailedError):
    """表达式规模超过上限，拒绝解析。

    这是防拒绝服务的第一道闸：没有上限时，一个嵌套极深的表达式就能让解析器
    长时间占满 CPU。
    """

    code = "EXPR_TOO_LARGE"


class IllegalConstructError(ValidationFailedError):
    """表达式中出现不允许的语法结构（属性访问、下标、推导式等）。

    这是替代 ``eval`` 的核心机制：不靠黑名单，靠白名单。
    """

    code = "ILLEGAL_CONSTRUCT"


class IllegalFunctionError(ValidationFailedError):
    code = "ILLEGAL_FUNCTION"


class UnknownSymbolError(ValidationFailedError):
    code = "UNKNOWN_SYMBOL"


class AmbiguousNotationError(ValidationFailedError):
    """写法有歧义，无法在不猜测的前提下确定含义。

    典型场景：只写了 ``y''`` 但没有指明自变量是 ``t`` 还是 ``x``。
    方案 §6.3 的要求是「报错并给出可接受的写法」，不是静默取默认值。
    """

    code = "AMBIGUOUS_NOTATION"
