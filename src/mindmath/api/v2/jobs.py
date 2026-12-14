"""作业端点：状态查询、SSE 进度流、取消（§8.5）。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from mindmath.api.deps import get_job_pool
from mindmath.schemas.job import JobStatus
from mindmath.worker.pool import JobPool

router = APIRouter(tags=["jobs"])

_TERMINAL_STATES = frozenset({"succeeded", "failed", "cancelled"})
_POLL_INTERVAL_S = 0.25
_MAX_STREAM_S = 30 * 60


@router.get("/jobs", response_model=list[JobStatus], summary="作业列表")
async def list_jobs(
    pool: Annotated[JobPool, Depends(get_job_pool)],
) -> list[JobStatus]:
    return [JobStatus(**job.to_dict()) for job in pool.list()]


@router.get("/jobs/{job_id}", response_model=JobStatus, summary="作业状态")
async def get_job(
    job_id: str,
    pool: Annotated[JobPool, Depends(get_job_pool)],
) -> JobStatus:
    return JobStatus(**pool.snapshot(job_id))


@router.post("/jobs/{job_id}/cancel", response_model=JobStatus, summary="请求取消作业")
async def cancel_job(
    job_id: str,
    pool: Annotated[JobPool, Depends(get_job_pool)],
) -> JobStatus:
    pool.cancel(job_id)
    return JobStatus(**pool.snapshot(job_id))


@router.get(
    "/jobs/{job_id}/events",
    summary="作业进度事件流（SSE）",
    response_class=StreamingResponse,
)
async def job_events(
    job_id: str,
    pool: Annotated[JobPool, Depends(get_job_pool)],
) -> StreamingResponse:
    # 先取一次：作业不存在时立刻 404，而不是开一个永远静默的流
    pool.get(job_id)

    async def stream() -> AsyncIterator[str]:
        elapsed = 0.0
        while elapsed < _MAX_STREAM_S:
            snapshot = pool.snapshot(job_id)
            payload = json.dumps(snapshot, ensure_ascii=False)
            yield f"event: progress\ndata: {payload}\n\n"
            if snapshot["state"] in _TERMINAL_STATES:
                yield f"event: done\ndata: {payload}\n\n"
                return
            await asyncio.sleep(_POLL_INTERVAL_S)
            elapsed += _POLL_INTERVAL_S
        # 超时后主动收尾，避免连接悬挂
        yield 'event: timeout\ndata: {"reason":"stream_timeout"}\n\n'

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
