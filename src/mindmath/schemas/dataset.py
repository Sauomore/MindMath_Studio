"""数据集相关契约（§8.3）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DatasetSummary(BaseModel):
    """数据集列表项 / 详情。"""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    original_filename: str
    size_bytes: int
    row_count: int
    column_count: int
    encoding: str = Field(description="探测到的源文件编码")
    delimiter: str = Field(description="探测到的分隔符；制表符以 \\t 表示")
    version: int
    status: str
    warnings: list[str] = Field(default_factory=list, description="导入期的非致命问题")
    created_at: datetime | None = None


class ColumnInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    type: str = Field(description="DuckDB 类型名，如 BIGINT / DOUBLE / VARCHAR")
    hidden: bool = Field(default=False, description="内部列（如 __rid）不展示")


class RowsPage(BaseModel):
    """行分页响应。使用键集翻页（``after_rid``）而非 OFFSET（§7.2）。"""

    model_config = ConfigDict(extra="forbid")

    rows: list[dict[str, Any]]
    columns: list[ColumnInfo]
    next_after_rid: int | None = Field(
        default=None, description="下一页的游标；为 null 表示已是最后一页"
    )
    total_rows: int = Field(description="数据集总行数（来自元数据，不是本页的行数）")
    version: int


class ColumnStatistics(BaseModel):
    """单列统计。数值列给出均值/分位数；文本列只有计数与极值。"""

    model_config = ConfigDict(extra="forbid")

    name: str
    type: str
    count: int | None = None
    null_percentage: float | None = None
    minimum: float | str | None = None
    maximum: float | str | None = None
    approx_unique: int | None = None
    average: float | None = None
    stddev: float | None = None
    q25: float | None = None
    q50: float | None = None
    q75: float | None = None


class DatasetStats(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    row_count: int
    columns: list[ColumnStatistics]


class ImportAccepted(BaseModel):
    """导入是作业，返回 202 + job_id（§8.5）。"""

    model_config = ConfigDict(extra="forbid")

    job_id: str
    kind: str = "import"
