"""FastAPI 依赖。"""

from __future__ import annotations

from fastapi import Depends, Request

from mindmath.config import AppConfig
from mindmath.services.dataset_service import DatasetService
from mindmath.services.diagnostics import DiagnosticsService
from mindmath.worker.pool import JobPool


def get_config(request: Request) -> AppConfig:
    cfg: AppConfig = request.app.state.config
    return cfg


def get_diagnostics(request: Request) -> DiagnosticsService:
    service: DiagnosticsService = request.app.state.diagnostics
    return service


def get_dataset_service(request: Request) -> DatasetService:
    service: DatasetService = request.app.state.datasets
    return service


def get_job_pool(request: Request) -> JobPool:
    pool: JobPool = request.app.state.jobs
    return pool


ConfigDep = Depends(get_config)
DiagnosticsDep = Depends(get_diagnostics)
DatasetServiceDep = Depends(get_dataset_service)
JobPoolDep = Depends(get_job_pool)
