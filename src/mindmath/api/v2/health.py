"""健康检查端点。

``/health`` 是启动握手与打包冒烟的唯一判据，因此**不要求令牌**
（见 ``api/middleware.py`` 的 ``_PUBLIC_PATHS``），且只暴露无敏感性的元信息。
"""

from __future__ import annotations

import platform

from fastapi import APIRouter, Depends

from mindmath import APP_NAME, __version__
from mindmath.api.deps import get_diagnostics
from mindmath.schemas.common import HealthResponse, VersionInfo
from mindmath.services.diagnostics import DiagnosticsService

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse, summary="健康检查")
async def health(
    diagnostics: DiagnosticsService = Depends(get_diagnostics),
) -> HealthResponse:
    snap = diagnostics.snapshot()
    return HealthResponse(
        status="ok",
        version=snap.version,
        mode=snap.mode,
        data_root=snap.data_root,
        db_schema=snap.db_schema,
        web_dist=snap.web_dist,
        preset_equations=snap.preset_equations,
        uptime_s=snap.uptime_s,
    )


@router.get("/version", response_model=VersionInfo, summary="版本信息")
async def version() -> VersionInfo:
    return VersionInfo(name=APP_NAME, version=__version__, python=platform.python_version())
