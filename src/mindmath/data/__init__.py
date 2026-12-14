"""数据访问层（P1 实现）。

所有对 DuckDB / Arrow / 文件系统的读写集中于此，是内核之外唯一的 IO 边界。
P0 期仅为占位，以保证目录结构与 import-linter 契约成立。
"""

from __future__ import annotations

__all__: list[str] = []
