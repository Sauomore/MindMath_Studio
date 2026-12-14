"""请求级上下文：trace_id 的生成与传播。"""

from __future__ import annotations

import secrets
from contextvars import ContextVar

_trace_id: ContextVar[str] = ContextVar("trace_id", default="-")


def new_trace_id() -> str:
    return secrets.token_hex(4)


def set_trace_id(value: str) -> None:
    _trace_id.set(value)


def get_trace_id() -> str:
    return _trace_id.get()
