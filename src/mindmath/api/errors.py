"""异常 → HTTP 响应的统一映射。

三条硬规则（修正 S-04）：

1. 任何异常都不得把 ``str(exc)`` 或 traceback 放进响应；
2. 未预期异常只返回 ``trace_id``，详情写日志；
3. 每条错误都带 ``code``，供前端本地化。
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse

from mindmath.errors import MindMathError
from mindmath.schemas.errors import ErrorBody

logger = logging.getLogger(__name__)


def _trace_id(request: Request) -> str:
    return str(getattr(request.state, "trace_id", "-"))


def _body(
    *,
    code: str,
    message: str,
    trace_id: str,
    field: str | None = None,
    detail: dict[str, Any] | None = None,
    hint: str | None = None,
) -> dict[str, Any]:
    return ErrorBody(
        code=code,
        message=message,
        field=field,
        detail=detail or {},
        hint=hint,
        trace_id=trace_id,
    ).model_dump()


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        """让 404 / 405 等框架级错误也遵循统一错误体。"""
        mapping = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 403: "FORBIDDEN"}
        return JSONResponse(
            status_code=exc.status_code,
            content=_body(
                code=mapping.get(exc.status_code, "HTTP_ERROR"),
                message=str(exc.detail),
                trace_id=_trace_id(request),
            ),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(MindMathError)
    async def _mindmath_error(request: Request, exc: MindMathError) -> JSONResponse:
        logger.warning(
            "%s -> %s: %s",
            request.url.path,
            exc.code,
            exc.message,
            extra={"trace_id": _trace_id(request)},
        )
        return JSONResponse(
            status_code=exc.http_status,
            content=_body(
                code=exc.code,
                message=exc.message,
                trace_id=_trace_id(request),
                field=exc.field,
                detail=exc.detail,
                hint=exc.hint,
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        first = errors[0] if errors else {}
        loc = ".".join(str(p) for p in first.get("loc", ()) if p not in ("body", "query"))
        return JSONResponse(
            status_code=400,
            content=_body(
                code="INVALID_REQUEST",
                message="Request payload failed schema validation.",
                trace_id=_trace_id(request),
                field=loc or None,
                detail={"errors": errors[:5]},
            ),
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:  # pragma: no cover
        trace_id = _trace_id(request)
        logger.exception(
            "%s -> 未处理异常", request.url.path, exc_info=exc, extra={"trace_id": trace_id}
        )
        return JSONResponse(
            status_code=500,
            content=_body(
                code="INTERNAL_ERROR",
                message="An unexpected internal error occurred.",
                trace_id=trace_id,
                hint="请查看应用日志中对应的 trace_id。",
            ),
        )
