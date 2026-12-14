"""跨层异常类型。

放在顶层而非 ``api/`` 之下，是为了让 **kernel 可以抛出它而不依赖 HTTP 层**
（import-linter 会拒绝 ``kernel → api`` 的依赖）。
HTTP 状态码只作为类属性存在——kernel 抛异常时并不关心它，由 ``api/errors.py`` 负责映射。
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "ConflictError",
    "ForbiddenPathError",
    "InternalError",
    "MindMathError",
    "NotFoundError",
    "UnauthorizedError",
    "ValidationFailedError",
]


class MindMathError(Exception):
    """所有可预期错误的基类。

    契约（§8.4）：每条错误都必须能回答三个问题——
    哪个字段（``field``）、为什么不行（``message`` + ``detail``）、怎么改（``hint``）。
    """

    code: str = "INTERNAL_ERROR"
    http_status: int = 500

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        field: str | None = None,
        detail: dict[str, Any] | None = None,
        hint: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        self.field = field
        self.detail: dict[str, Any] = detail or {}
        self.hint = hint

    def __str__(self) -> str:  # pragma: no cover - 仅用于日志可读性
        return f"[{self.code}] {self.message}"


class ValidationFailedError(MindMathError):
    """语义校验失败（HTTP 422）。表达式、量纲、CFL、边界条件等均属此类。"""

    code = "VALIDATION_FAILED"
    http_status = 422


class NotFoundError(MindMathError):
    code = "NOT_FOUND"
    http_status = 404


class ConflictError(MindMathError):
    code = "CONFLICT"
    http_status = 409


class UnauthorizedError(MindMathError):
    code = "UNAUTHORIZED"
    http_status = 401


class ForbiddenPathError(MindMathError):
    code = "FORBIDDEN_PATH"
    http_status = 403


class InternalError(MindMathError):
    code = "INTERNAL_ERROR"
    http_status = 500
