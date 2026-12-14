"""MindMath Studio —— 科研级桌面科学计算平台。

分层约定（详见 docs/adr 与架构方案 §4.1）::

    desktop / api  →  services  →  data / storage
                          ↓
                       kernel    （纯函数，无 IO、无全局状态）

`kernel` 不得依赖任何上层或任何 IO 库，由 import-linter 在 CI 中强制。
"""

from __future__ import annotations

__all__ = ["APP_NAME", "APP_SLUG", "DOC_ID", "__version__"]

APP_NAME = "MindMath Studio"
APP_SLUG = "MindMath"
DOC_ID = "MMS-ARCH-2026-002"

# 版本号唯一来源：安装器、UI、API 与可重现脚本的版本戳都从这里取。
__version__ = "2.0.0.dev0"
