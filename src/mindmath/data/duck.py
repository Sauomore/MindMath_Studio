"""DuckDB 连接管理（方案 §7.2）。

关键约束：**同一进程内不能对同一个 ``.duckdb`` 文件打开两次**——DuckDB 会报
「Could not set lock on file」。因此必须按路径缓存连接，而不是每个请求新建。

并发策略：DuckDB 的 Python 连接对象不是为多线程并发调用设计的。这里为每个数据集
配一把可重入锁，把「一个数据集上的查询」串行化。读操作足够快，正确性优先。
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import duckdb

logger = logging.getLogger(__name__)

__all__ = ["DatasetSession", "DuckDBRegistry"]


@dataclass
class _Handle:
    """一个已打开的数据集文件。"""

    connection: duckdb.DuckDBPyConnection
    lock: threading.RLock = field(default_factory=threading.RLock)
    queries: int = 0


class DatasetSession:
    """一次数据集访问的句柄：连接 + 该数据集的锁。"""

    __slots__ = ("_handle", "path")

    def __init__(self, handle: _Handle, path: Path) -> None:
        self._handle = handle
        self.path = path

    def execute(self, sql: str, params: list[object] | None = None) -> duckdb.DuckDBPyConnection:
        """在数据集锁内执行 SQL，返回已可 fetch 的游标。"""
        with self._handle.lock:
            self._handle.queries += 1
            return self._handle.connection.execute(sql, params or [])

    @property
    def connection(self) -> duckdb.DuckDBPyConnection:
        return self._handle.connection

    @property
    def lock(self) -> threading.RLock:
        return self._handle.lock


class DuckDBRegistry:
    """按文件路径缓存连接，并提供会话式访问。"""

    def __init__(
        self,
        *,
        memory_limit: str = "2GB",
        threads: int = 4,
        temp_dir: Path | None = None,
    ) -> None:
        self._memory_limit = memory_limit
        self._threads = threads
        self._temp_dir = temp_dir
        self._handles: dict[Path, _Handle] = {}
        self._registry_lock = threading.Lock()

    # ── 连接 ────────────────────────────────────────────────────
    def _connect(self, path: Path, *, read_only: bool = False) -> duckdb.DuckDBPyConnection:
        config: dict[str, str | bool | int | float | list[str]] = {
            "memory_limit": self._memory_limit,
            "threads": str(self._threads),
        }
        if self._temp_dir is not None:
            self._temp_dir.mkdir(parents=True, exist_ok=True)
            config["temp_directory"] = str(self._temp_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        return duckdb.connect(str(path), read_only=read_only, config=config)

    def session(self, path: Path) -> DatasetSession:
        """取得（或建立）某个数据集文件的会话。"""
        resolved = path.resolve()
        with self._registry_lock:
            handle = self._handles.get(resolved)
            if handle is None:
                handle = _Handle(connection=self._connect(resolved))
                self._handles[resolved] = handle
                logger.debug("已打开数据集连接: %s", resolved)
        return DatasetSession(handle, resolved)

    @contextmanager
    def scratch(self) -> Iterator[duckdb.DuckDBPyConnection]:
        """一个内存库连接，用于临时性操作（不落盘）。"""
        connection = duckdb.connect(":memory:")
        try:
            connection.execute(f"SET memory_limit='{self._memory_limit}'")
            connection.execute(f"SET threads={self._threads}")
            yield connection
        finally:
            connection.close()

    # ── 生命周期 ────────────────────────────────────────────────
    def close(self, path: Path) -> None:
        resolved = path.resolve()
        with self._registry_lock:
            handle = self._handles.pop(resolved, None)
        if handle is not None:
            with handle.lock:
                handle.connection.close()
            logger.debug("已关闭数据集连接: %s", resolved)

    def close_all(self) -> None:
        with self._registry_lock:
            handles = list(self._handles.values())
            self._handles.clear()
        for handle in handles:
            with handle.lock:
                try:
                    handle.connection.close()
                except Exception:
                    logger.debug("关闭连接失败", exc_info=True)

    @property
    def open_datasets(self) -> int:
        """当前保持打开的连接数（用于健康检查与泄漏排查）。"""
        return len(self._handles)
