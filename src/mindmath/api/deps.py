"""FastAPI 依赖。"""

from __future__ import annotations

from fastapi import Depends, Request

from mindmath.config import AppConfig
from mindmath.services.diagnostics import DiagnosticsService


def get_config(request: Request) -> AppConfig:
    cfg: AppConfig = request.app.state.config
    return cfg


def get_diagnostics(request: Request) -> DiagnosticsService:
    service: DiagnosticsService = request.app.state.diagnostics
    return service


ConfigDep = Depends(get_config)
DiagnosticsDep = Depends(get_diagnostics)
