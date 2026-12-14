"""通用响应契约。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    """``GET /api/v2/health`` 的响应。

    它是启动握手与打包冒烟的唯一判据（§4.2 步骤 7、§10.3.2）。
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    version: str
    mode: str
    data_root: str
    db_schema: int = Field(description="SQLite schema 版本；0 表示尚未迁移")
    web_dist: bool = Field(description="前端产物是否存在")
    preset_equations: int = Field(description="已加载的预设方程数量")
    uptime_s: float


class VersionInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    version: str
    python: str
