"""数据集编辑（清洗）的对外模型（P1）。

操作是**判别联合**：每种 ``op`` 有自己的字段。校验放在 pydantic，
因此非法组合在进入服务层之前就被挡住，不会走到 SQL 构造。
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

__all__ = [
    "CastColumn",
    "ColumnVersionOut",
    "DatasetEditRequest",
    "DatasetEditResult",
    "DropDuplicates",
    "DropMissing",
    "EditOperation",
    "FillMissing",
    "FilterRows",
    "NormalizeColumn",
    "Outliers",
    "RenameColumn",
]

ColumnName = Annotated[str, Field(min_length=1, max_length=512)]


class FillMissing(BaseModel):
    op: Literal["fill_missing"]
    column: ColumnName
    strategy: Literal["mean", "median", "zero", "ffill", "value"] = "mean"
    value: float | str | None = None


class DropMissing(BaseModel):
    op: Literal["drop_missing"]
    columns: tuple[ColumnName, ...] = ()
    how: Literal["any", "all"] = "any"


class DropDuplicates(BaseModel):
    op: Literal["drop_duplicates"]
    columns: tuple[ColumnName, ...] = ()


class FilterRows(BaseModel):
    """结构化筛选：只支持「列 运算符 值」，不支持任意表达式。

    这是刻意的取舍：自由表达式要翻译成 SQL 才能下推，而把用户文本拼进 SQL
    是注入面的正门。结构化表单覆盖了绝大多数清洗场景，且完全可校验。
    """

    op: Literal["filter"]
    column: ColumnName
    operator: Literal[">", ">=", "<", "<=", "==", "!=", "is_null", "not_null"] = ">"
    value: float | str | None = None
    mode: Literal["keep", "drop"] = "keep"


class RenameColumn(BaseModel):
    op: Literal["rename_column"]
    column: ColumnName
    new_name: Annotated[str, Field(min_length=1, max_length=512)]


class CastColumn(BaseModel):
    op: Literal["cast_column"]
    column: ColumnName
    target: Literal[
        "double", "float", "bigint", "integer", "varchar", "text", "boolean", "date", "timestamp"
    ]


class Outliers(BaseModel):
    """异常值：``flag`` 只加标记列，``drop`` / ``clip`` 才动数据。"""

    op: Literal["outliers"]
    columns: tuple[ColumnName, ...] = ()
    method: Literal["iqr", "zscore", "mad"] = "iqr"
    action: Literal["flag", "drop", "clip"] = "flag"
    factor: Annotated[float, Field(gt=0, lt=100)] = 1.5


class NormalizeColumn(BaseModel):
    op: Literal["normalize"]
    column: ColumnName
    method: Literal["minmax", "zscore"] = "minmax"


EditOperation = Annotated[
    FillMissing
    | DropMissing
    | DropDuplicates
    | FilterRows
    | RenameColumn
    | CastColumn
    | Outliers
    | NormalizeColumn,
    Field(discriminator="op"),
]


class DatasetEditRequest(BaseModel):
    """一次编辑提交。

    ``base_version`` 是乐观并发控制：提交时若数据集已被别人改过，
    服务端返回 409，而不是把两次编辑悄悄叠加。
    """

    base_version: Annotated[int, Field(ge=1)]
    operations: Annotated[list[EditOperation], Field(min_length=1, max_length=64)]
    message: Annotated[str, Field(max_length=512)] = ""


class ColumnVersionOut(BaseModel):
    version: int
    kind: str
    summary: str
    row_count: int
    column_count: int
    created_at: str | None = None


class DatasetEditResult(BaseModel):
    dataset_id: str
    version: int
    row_count: int
    column_count: int
    rows_before: int
    columns_before: int
    summaries: list[str]
    warnings: list[str] = []
