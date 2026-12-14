"""后台作业线程池（方案 §8.5）。

长任务必须离开 HTTP 请求线程：导入 GB 级文件、求解 PDE、训练模型都可能是分钟级。
这里提供三条能力：**进度上报**、**协作式取消**、**结构化结果**。

取消是协作式的：Python 线程无法被安全强杀，任务必须在循环中主动调用
``ctx.check_cancelled()``。「点了取消立刻停」这个承诺只在任务配合履行时才成立，
界面文案也必须如此说明。
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from mindmath.errors import MindMathError, NotFoundError

logger = logging.getLogger(__name__)

__all__ = ["Job", "JobCancelledError", "JobContext", "JobPool", "JobState"]


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


_TERMINAL = frozenset({JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED})


class JobCancelledError(RuntimeError):
    """任务检测到取消请求后抛出。"""


@dataclass
class Job:
    """作业状态。字段的读写都必须持有 JobPool 的锁。"""

    id: str
    kind: str
    state: JobState = JobState.QUEUED
    progress: float = 0.0
    message: str = ""
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None

    @property
    def is_terminal(self) -> bool:
        return self.state in _TERMINAL

    @property
    def elapsed_s(self) -> float | None:
        if self.started_at is None:
            return None
        end = self.finished_at or time.time()
        return round(end - self.started_at, 3)

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.id,
            "kind": self.kind,
            "state": str(self.state),
            "progress": round(self.progress, 4),
            "message": self.message,
            "elapsed_s": self.elapsed_s,
            "result": self.result,
            "error": self.error,
        }


class JobContext:
    """传给任务的句柄。任务只通过它与外界交互。"""

    __slots__ = ("_cancelled", "_job_id", "_pool")

    def __init__(
        self,
        job_id: str,
        pool: JobPool,
        cancel_event: threading.Event,
    ) -> None:
        self._job_id = job_id
        self._pool = pool
        self._cancelled = cancel_event

    @property
    def job_id(self) -> str:
        return self._job_id

    @property
    def is_cancelled(self) -> bool:
        return self._cancelled.is_set()

    def report(self, progress: float, message: str = "") -> None:
        """上报进度（0–1）。可高频调用，内部只做一次加锁赋值。"""
        self._pool._update_progress(self._job_id, progress, message)

    def check_cancelled(self) -> None:
        """在耗时循环内定期调用；被取消时抛 :class:`JobCancelledError`。"""
        if self._cancelled.is_set():
            raise JobCancelledError(f"作业 {self._job_id} 已取消")


class JobPool:
    """定长线程池 + 作业登记表。"""

    def __init__(self, *, max_workers: int = 2, retain: int = 64) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="mm-job")
        self._retain = retain
        self._lock = threading.RLock()
        self._jobs: dict[str, Job] = {}
        self._cancels: dict[str, threading.Event] = {}

    # ── 提交与执行 ──────────────────────────────────────────────
    def submit(
        self,
        kind: str,
        fn: Callable[[JobContext], dict[str, Any] | None],
        *,
        job_id: str | None = None,
    ) -> Job:
        job = Job(id=job_id or uuid.uuid4().hex, kind=kind)
        cancel_event = threading.Event()
        with self._lock:
            self._jobs[job.id] = job
            self._cancels[job.id] = cancel_event
            self._evict_locked()
        self._executor.submit(self._run, job, fn, cancel_event)
        logger.info("作业已入队: %s (%s)", job.id, kind)
        return job

    def _run(
        self,
        job: Job,
        fn: Callable[[JobContext], dict[str, Any] | None],
        cancel_event: threading.Event,
    ) -> None:
        context = JobContext(job.id, self, cancel_event)
        with self._lock:
            job.state = JobState.RUNNING
            job.started_at = time.time()
            job.message = "运行中"

        try:
            result = fn(context)
        except JobCancelledError:
            logger.info("作业已取消: %s", job.id)
            with self._lock:
                job.state = JobState.CANCELLED
                job.message = "已取消"
        except MindMathError as exc:
            logger.warning("作业失败: %s -> %s", job.id, exc.code)
            with self._lock:
                job.state = JobState.FAILED
                job.message = exc.message
                job.error = {
                    "code": exc.code,
                    "message": exc.message,
                    "hint": exc.hint,
                    "detail": exc.detail,
                }
        except Exception:  # 作业内的任何异常都必须被收容
            logger.exception("作业内部错误: %s", job.id)
            with self._lock:
                job.state = JobState.FAILED
                job.message = "内部错误"
                # 不把异常字符串回传给前端（S-04），只给 trace_id 级别的线索
                job.error = {"code": "INTERNAL_ERROR", "message": "作业执行失败，请查看日志。"}
        else:
            with self._lock:
                job.state = JobState.SUCCEEDED
                job.progress = 1.0
                job.message = "已完成"
                job.result = result
        finally:
            with self._lock:
                job.finished_at = time.time()
                self._cancels.pop(job.id, None)

    # ── 查询 ────────────────────────────────────────────────────
    def get(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise NotFoundError("作业不存在或已被清理", detail={"job_id": job_id})
        return job

    def snapshot(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            return self.get(job_id).to_dict()

    def list(self) -> list[Job]:
        with self._lock:
            return sorted(self._jobs.values(), key=lambda job: job.created_at, reverse=True)

    def cancel(self, job_id: str) -> bool:
        """请求取消。返回 False 表示作业已结束或不存在。"""
        with self._lock:
            job = self._jobs.get(job_id)
            event = self._cancels.get(job_id)
        if job is None:
            raise NotFoundError("作业不存在或已被清理", detail={"job_id": job_id})
        if job.is_terminal or event is None:
            return False
        event.set()
        logger.info("已请求取消作业: %s", job_id)
        return True

    def cancel_all(self) -> None:
        with self._lock:
            events = list(self._cancels.values())
        for event in events:
            event.set()

    # ── 内部 ────────────────────────────────────────────────────
    def _update_progress(self, job_id: str, progress: float, message: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.is_terminal:
                return
            job.progress = max(0.0, min(1.0, progress))
            if message:
                job.message = message

    def _evict_locked(self) -> None:
        if len(self._jobs) <= self._retain:
            return
        finished = sorted(
            (job for job in self._jobs.values() if job.is_terminal),
            key=lambda job: job.finished_at or 0.0,
        )
        for job in finished[: max(1, len(self._jobs) - self._retain)]:
            self._jobs.pop(job.id, None)

    # ── 生命周期 ────────────────────────────────────────────────
    def shutdown(self) -> None:
        """停止接受新作业，并取消在跑的作业。"""
        self.cancel_all()
        self._executor.shutdown(wait=False, cancel_futures=True)
        logger.info("作业池已关闭")

    @property
    def active_count(self) -> int:
        with self._lock:
            return sum(1 for job in self._jobs.values() if not job.is_terminal)
