"""API v2 路由聚合。"""

from __future__ import annotations

from fastapi import APIRouter

from mindmath.api.v2 import datasets, health, jobs, kernel

router = APIRouter()
router.include_router(health.router)
router.include_router(datasets.router)
router.include_router(jobs.router)
router.include_router(kernel.router)

__all__ = ["router"]
