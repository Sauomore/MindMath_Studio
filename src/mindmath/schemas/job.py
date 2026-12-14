"""作业相关契约（§8.5）。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

JobStateLiteral = Literal["queued", "running", "succeeded", "failed", "cancelled"]


class JobError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    hint: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)


class JobStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    kind: str
    state: JobStateLiteral
    progress: float = Field(ge=0.0, le=1.0)
    message: str = ""
    elapsed_s: float | None = None
    result: dict[str, Any] | None = None
    error: JobError | None = None
