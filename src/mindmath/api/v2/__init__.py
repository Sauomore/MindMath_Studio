"""API v2 路由聚合。"""

from __future__ import annotations

from fastapi import APIRouter

from mindmath.api.v2 import health

router = APIRouter()
router.include_router(health.router)

__all__ = ["router"]
