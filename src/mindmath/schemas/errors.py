"""统一错误体（§8.4）。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ErrorBody(BaseModel):
    """所有非 2xx 响应的统一形状。

    前端按 ``code`` 查本地化文案（§9.5），因此 ``message`` 是给开发者看的
    英文兜底文案，**不是**给最终用户的界面文案。
    """

    model_config = ConfigDict(extra="forbid")

    code: str = Field(description="机器可读的错误标识，前端据此查 i18n 文案")
    message: str = Field(description="开发者可读的描述（英文兜底）")
    field: str | None = Field(default=None, description="出错字段的路径，如有")
    detail: dict[str, Any] = Field(default_factory=dict, description="结构化上下文")
    hint: str | None = Field(default=None, description="如何修正——最有价值的一段")
    trace_id: str = Field(description="与服务端日志对应的追踪 ID")
