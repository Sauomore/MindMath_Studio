"""领域内核。

铁律（方案 §4.1）：**纯函数、无 IO、无全局可变状态**。

本包不得 import ``fastapi`` / ``sqlalchemy`` / ``webview`` / ``duckdb``，
也不得 import ``mindmath`` 的 api / services / data / storage / desktop 任何模块。
该约束由 ``pyproject.toml`` 中的 import-linter 契约在 CI 中强制。
"""

from __future__ import annotations

__all__ = ["errors", "metrics"]
