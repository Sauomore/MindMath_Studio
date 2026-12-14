"""认证与追踪中间件。"""

from __future__ import annotations

import logging
import secrets
import time

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from mindmath.api.context import new_trace_id, set_trace_id
from mindmath.schemas.errors import ErrorBody

logger = logging.getLogger(__name__)

# 无需令牌即可访问的路径：只有健康检查（启动握手、打包冒烟、运维探针）。
_PUBLIC_PATHS = frozenset({"/api/v2/health"})


class TraceMiddleware(BaseHTTPMiddleware):
    """为每个请求分配 trace_id，并回写响应头。"""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        trace_id = new_trace_id()
        set_trace_id(trace_id)
        request.state.trace_id = trace_id
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Trace-Id"] = trace_id
        elapsed_ms = (time.perf_counter() - started) * 1000
        if request.url.path.startswith("/api/"):
            logger.debug(
                "%s %s -> %s (%.1f ms)",
                request.method,
                request.url.path,
                response.status_code,
                elapsed_ms,
            )
        return response


class TokenAuthMiddleware(BaseHTTPMiddleware):
    """本地 API 的共享令牌校验（修正旧版 CORS 全开、无认证的 S-03）。

    令牌在进程启动时随机生成，同源的桌面外壳与前端知道它；
    本机其它程序即便发现端口，也无法调用 API。

    """

    def __init__(
        self,
        app: object,
        *,
        token: str,
        extra_public: frozenset[str] = frozenset(),
    ) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._token = token
        self._public = _PUBLIC_PATHS | extra_public

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        if not path.startswith("/api/") or path in self._public:
            return await call_next(request)

        supplied = request.headers.get("X-MM-Token") or request.query_params.get("token") or ""
        if not secrets.compare_digest(supplied, self._token):
            body = ErrorBody(
                code="UNAUTHORIZED",
                message="Missing or invalid session token.",
                hint="桌面模式下请从启动 URL 的 token 参数获取；本机其它程序不应直接调用 API。",
                trace_id=getattr(request.state, "trace_id", "-"),
            )
            return JSONResponse(status_code=401, content=body.model_dump())
        return await call_next(request)
