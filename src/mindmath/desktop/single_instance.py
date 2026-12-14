"""单实例锁。

两个实例同时打开同一个工作区会争用 SQLite 与 DuckDB 文件，后果是数据损坏级别的。
因此桌面与 ``--web`` 模式都必须先取锁。
"""

from __future__ import annotations

import hashlib
import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

__all__ = ["SingleInstance"]

_MUTEX_HANDLE_ATTR = "_mindmath_mutex_handle"


def _mutex_name(root: Path) -> str:
    digest = hashlib.sha256(str(root).casefold().encode("utf-8")).hexdigest()[:16]
    return f"Global\\MindMathStudio-{digest}"


class SingleInstance:
    """基于 Windows 命名互斥体的单实例保护；非 Windows 平台退化为无操作。"""

    def __init__(self, data_root: Path) -> None:
        self._name = _mutex_name(data_root)
        self._handle: int | None = None

    def acquire(self) -> bool:
        if sys.platform != "win32":
            return True
        try:
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.restype = wintypes.HANDLE
            kernel32.CreateMutexW.argtypes = (wintypes.LPCVOID, wintypes.BOOL, wintypes.LPCWSTR)
            handle = kernel32.CreateMutexW(None, False, self._name)
            last_error = ctypes.get_last_error()
            if not handle:
                logger.warning("创建互斥体失败，继续以无保护方式运行")
                return True
            if last_error == 183:  # ERROR_ALREADY_EXISTS
                kernel32.CloseHandle(handle)
                return False
            self._handle = int(handle)
            return True
        except Exception:
            logger.exception("单实例锁不可用，继续运行")
            return True

    def release(self) -> None:
        if self._handle is None or sys.platform != "win32":
            return
        try:
            import ctypes

            ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(self._handle))
        except Exception:
            logger.debug("释放互斥体失败", exc_info=True)
        finally:
            self._handle = None
