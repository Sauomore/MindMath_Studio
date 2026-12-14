"""FastAPI 应用工厂。

只在 ``__main__`` 与测试中被调用；不在此处初始化数据库——
存储初始化是启动编排的一部分（§4.2 步骤 4），由调用方显式完成。
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from starlette.staticfiles import StaticFiles

from mindmath import APP_NAME, __version__
from mindmath.api.errors import register_exception_handlers
from mindmath.api.middleware import TokenAuthMiddleware, TraceMiddleware
from mindmath.api.v2 import router as v2_router
from mindmath.config import AppConfig, web_dist
from mindmath.data.duck import DuckDBRegistry
from mindmath.services.dataset_service import DatasetService
from mindmath.services.diagnostics import DiagnosticsService
from mindmath.worker.pool import JobPool

logger = logging.getLogger(__name__)

_PLACEHOLDER = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>{name} {version}</title>
<style>
  body{{font-family:"Microsoft YaHei",system-ui,sans-serif;background:#f5f9fc;color:#1c2733;
       display:flex;align-items:center;justify-content:center;height:100vh;margin:0}}
  .card{{background:#fff;border:1px solid #d9e3ec;border-top:4px solid #12456f;border-radius:4px;
        padding:28px 34px;max-width:620px;box-shadow:0 8px 28px rgba(18,69,111,.08)}}
  h1{{margin:0 0 6px;font-size:19px;color:#12456f}}
  .sub{{color:#64798c;font-size:12.5px;margin-bottom:18px}}
  code{{background:#eef2f6;padding:1px 5px;border-radius:3px;font-size:12.5px;color:#7a271a}}
  ul{{margin:10px 0 0;padding-left:20px;font-size:13px;line-height:1.9}}
  a{{color:#0f766e}}
</style></head><body><div class="card">
  <h1>{name} {version}</h1>
  <div class="sub">后端已就绪，但尚未构建前端产物 / Backend is up, but the web bundle is missing.</div>
  <p>请执行下面的命令生成前端，然后刷新此页：</p>
  <p><code>cd web &amp;&amp; npm install &amp;&amp; npm run build</code></p>
  <ul>
    <li>API 文档 / API docs: <a href="/api/v2/docs">/api/v2/docs</a></li>
    <li>健康检查 / Health: <a href="/api/v2/health">/api/v2/health</a></li>
  </ul>
</div></body></html>"""


def _mount_frontend(app: FastAPI) -> None:
    """挂载前端产物；缺失时给出可操作的占位页而不是 404 白屏。"""
    dist = web_dist()
    index = dist / "index.html"
    if index.is_file():
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")
        logger.info("已挂载前端产物: %s", dist)
        return

    logger.warning("前端产物缺失（%s），将提供占位页", dist)

    @app.get("/", include_in_schema=False, response_class=HTMLResponse)
    async def _placeholder() -> HTMLResponse:
        return HTMLResponse(_PLACEHOLDER.format(name=APP_NAME, version=__version__))


def create_app(cfg: AppConfig) -> FastAPI:
    docs_enabled = cfg.dev_mode

    registry = DuckDBRegistry(
        memory_limit=cfg.duck_memory_limit,
        threads=cfg.duck_threads,
        temp_dir=cfg.paths.cache / "duckdb_tmp",
    )
    datasets = DatasetService(cfg, registry)
    jobs = JobPool(max_workers=2)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            # 退出编排（§4.2）：先取消在跑作业，再关闭数据库连接
            jobs.shutdown()
            registry.close_all()

    app = FastAPI(
        title=APP_NAME,
        version=__version__,
        description="科研级桌面科学计算平台 —— 本地 API",
        docs_url="/api/v2/docs" if docs_enabled else None,
        redoc_url=None,
        openapi_url="/api/v2/openapi.json" if docs_enabled else None,
        lifespan=lifespan,
    )

    app.state.config = cfg
    app.state.diagnostics = DiagnosticsService(cfg)
    app.state.datasets = datasets
    app.state.jobs = jobs
    app.state.duck = registry

    # 开发模式下把 API 文档设为公开：它只暴露 schema，不含用户数据，
    # 且浏览器无法携带 X-MM-Token 访问 /docs 页面。
    dev_public = (
        frozenset({"/api/v2/docs", "/api/v2/openapi.json"}) if docs_enabled else frozenset()
    )

    # 注意添加顺序：后添加者位于外层。Trace 必须在 TokenAuth 之外，
    # 这样未通过鉴权的请求也能带上 trace_id。
    app.add_middleware(TokenAuthMiddleware, token=cfg.session_token, extra_public=dev_public)
    app.add_middleware(TraceMiddleware)

    register_exception_handlers(app)
    app.include_router(v2_router, prefix="/api/v2")
    _mount_frontend(app)
    return app
