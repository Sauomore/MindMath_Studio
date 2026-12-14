"""作业池：进度上报、协作式取消、失败收容。"""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest

from mindmath.errors import MindMathError, NotFoundError
from mindmath.worker.pool import (
    JobCancelledError,
    JobContext,
    JobPool,
    JobState,
)


@pytest.fixture
def pool() -> JobPool:
    created = JobPool(max_workers=2)
    try:
        yield created
    finally:
        created.shutdown()


def _wait(pool: JobPool, job_id: str, timeout: float = 5.0) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = pool.get(job_id)
        if job.is_terminal:
            return job
        time.sleep(0.01)
    raise AssertionError("作业未在超时内结束")


def test_successful_job_records_result(pool: JobPool) -> None:
    job = pool.submit("demo", lambda _ctx: {"answer": 42})
    finished = _wait(pool, job.id)
    assert finished.state == JobState.SUCCEEDED
    assert finished.result == {"answer": 42}
    assert finished.progress == 1.0
    assert finished.elapsed_s is not None


def test_progress_is_reported(pool: JobPool) -> None:
    def work(ctx: JobContext) -> dict[str, Any]:
        for step in range(1, 5):
            ctx.report(step / 4, f"步骤 {step}")
        return {}

    job = pool.submit("demo", work)
    finished = _wait(pool, job.id)
    assert finished.state == JobState.SUCCEEDED
    assert finished.progress == 1.0


def test_domain_error_becomes_structured_failure(pool: JobPool) -> None:
    class BoomError(MindMathError):
        code = "BOOM"
        http_status = 422

    def work(_ctx: JobContext) -> None:
        raise BoomError("炸了", hint="修一下")

    job = pool.submit("demo", work)
    finished = _wait(pool, job.id)
    assert finished.state == JobState.FAILED
    assert finished.error is not None
    assert finished.error["code"] == "BOOM"
    assert finished.error["hint"] == "修一下"


def test_unexpected_exception_is_masked(pool: JobPool) -> None:
    """未预期异常不得把 message/str(exc) 原样回传（S-04）。"""

    def work(_ctx: JobContext) -> None:
        raise RuntimeError("C:\\secret\\path\\leak.py line 42")

    job = pool.submit("demo", work)
    finished = _wait(pool, job.id)
    assert finished.state == JobState.FAILED
    assert finished.error is not None
    assert finished.error["code"] == "INTERNAL_ERROR"
    assert "secret" not in finished.error["message"]


def test_cancel_stops_cooperative_job(pool: JobPool) -> None:
    started = threading.Event()

    def work(ctx: JobContext) -> None:
        started.set()
        for _ in range(10_000):
            ctx.check_cancelled()
            time.sleep(0.002)

    job = pool.submit("demo", work)
    assert started.wait(timeout=5.0), "作业应已开始"
    assert pool.cancel(job.id) is True
    finished = _wait(pool, job.id)
    assert finished.state == JobState.CANCELLED


def test_cancel_after_finish_returns_false(pool: JobPool) -> None:
    job = pool.submit("demo", lambda _ctx: {})
    _wait(pool, job.id)
    assert pool.cancel(job.id) is False


def test_cancel_all_marks_running_jobs(pool: JobPool) -> None:
    def work(ctx: JobContext) -> None:
        for _ in range(5_000):
            ctx.check_cancelled()
            time.sleep(0.002)

    job = pool.submit("demo", work)
    pool.cancel_all()
    finished = _wait(pool, job.id)
    assert finished.state == JobState.CANCELLED


def test_unknown_job_raises_not_found(pool: JobPool) -> None:
    with pytest.raises(NotFoundError):
        pool.get("does-not-exist")
    with pytest.raises(NotFoundError):
        pool.cancel("does-not-exist")


def test_snapshot_shape_matches_contract(pool: JobPool) -> None:
    job = pool.submit("demo", lambda _ctx: {"ok": True})
    _wait(pool, job.id)
    snapshot = pool.snapshot(job.id)
    assert set(snapshot) == {
        "job_id",
        "kind",
        "state",
        "progress",
        "message",
        "elapsed_s",
        "result",
        "error",
    }


def test_job_cancelled_propagates_from_task(pool: JobPool) -> None:
    def work(_ctx: JobContext) -> None:
        raise JobCancelledError("主动退出")

    job = pool.submit("demo", work)
    finished = _wait(pool, job.id)
    assert finished.state == JobState.CANCELLED
