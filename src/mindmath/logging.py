"""日志配置。

两个约束来自方案：

1. **必须落盘**（§12.2 P0 退出条件）——日志滚动写入 ``<data>/logs/``。
2. **不得泄露到 HTTP 响应**（修正 S-04）——详细异常只进日志，响应里只给 trace_id。
"""

from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path

_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)-28s | %(message)s"
_DATEFMT = "%Y-%m-%d %H:%M:%S"
_CONFIGURED = False


class _TraceIdFilter(logging.Filter):
    """为每条日志补上 trace_id（未设置时为 ``-``），便于跨层排查。"""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "trace_id"):
            record.trace_id = "-"
        return True


def setup_logging(
    *,
    level: str = "INFO",
    log_dir: Path | None = None,
    max_bytes: int = 5 * 1024 * 1024,
    backup_count: int = 5,
) -> logging.Logger:
    """配置根日志器。重复调用是幂等的（测试中常见）。"""
    global _CONFIGURED

    root = logging.getLogger()
    if _CONFIGURED:
        root.setLevel(level.upper())
        return root

    root.setLevel(level.upper())
    root.handlers.clear()

    formatter = logging.Formatter(_FORMAT, datefmt=_DATEFMT)

    console = logging.StreamHandler(stream=sys.stderr)
    console.setFormatter(formatter)
    console.addFilter(_TraceIdFilter())
    root.addHandler(console)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            filename=log_dir / "mindmath.log",
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        file_handler.addFilter(_TraceIdFilter())
        root.addHandler(file_handler)

    # 第三方库在 INFO 级别过于聒噪
    for noisy in ("uvicorn.access", "watchfiles", "pythonnet"):
        logging.getLogger(noisy).setLevel("WARNING")

    _CONFIGURED = True
    return root
