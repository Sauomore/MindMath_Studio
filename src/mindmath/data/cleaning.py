"""清洗与编辑操作的 SQL 构造（方案 §7.4）。

设计原则：

1. **纯函数**：输入是「当前列定义 + 操作」，输出是「CTE 链 + 参数 + 说明」。
   不做 IO、不碰连接，因此可以脱离数据库逐条测试——这一层最容易在
   「列名拼错」「类型不匹配」「聚合写错」上出错，必须能单独验证。
2. **列名一律加引号并转义**：列名来自 ``DESCRIBE``（已校验存在），但仍按
   「可能包含引号」处理。
3. **值一律走占位符**：SQL 里只出现列标识符，不出现用户输入的字面量。
4. **操作串成 CTE 链**：整批要么全生效要么全不生效，不会留下改了一半的数据集。
5. **异常值：标记与删除分离**。``flag`` 只加一列布尔标记，``drop`` / ``clip``
   才动数据。v1.1 把「检测到」和「删掉」混在一步，用户看不到被删了什么。
"""

# ruff: noqa: S608
# 本模块整体是「SQL 构造器」，bandit 的 S608（字符串拼 SQL）会对每一处报警。
# 这里不是误报豁免，而是这套构造方式有明确约束：
#   * 只有**标识符**是拼进去的，且都经过 quote_identifier()——它拒绝控制字符
#     并把内部的 " 转义成 ""，标识符来自 DESCRIBE 的结果；
#   * 所有**取值**一律走 ? 占位符，SQL 文本里不出现用户数据；
#   * CAST 的目标类型来自 CAST_TARGETS 白名单，不是用户字符串。
# 真正的防线是 tests/unit/test_cleaning.py 里的注入用例。

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal

from mindmath.errors import ValidationFailedError

__all__ = [
    "CAST_TARGETS",
    "CleaningPlan",
    "ColumnMeta",
    "OutlierMethod",
    "build_plan",
    "quote_identifier",
]

OutlierMethod = Literal["iqr", "zscore", "mad"]

#: 允许的目标类型。白名单而非黑名单——类型转换是「用户可控的 SQL 结构」，
#: 必须严格枚举。
CAST_TARGETS: dict[str, str] = {
    "double": "DOUBLE",
    "float": "FLOAT",
    "bigint": "BIGINT",
    "integer": "INTEGER",
    "varchar": "VARCHAR",
    "text": "VARCHAR",
    "boolean": "BOOLEAN",
    "date": "DATE",
    "timestamp": "TIMESTAMP",
}

NUMERIC_TYPES = (
    "TINYINT",
    "SMALLINT",
    "INTEGER",
    "BIGINT",
    "HUGEINT",
    "UTINYINT",
    "USMALLINT",
    "UINTEGER",
    "UBIGINT",
    "FLOAT",
    "DOUBLE",
    "DECIMAL",
)

FILTER_OPERATORS: dict[str, str] = {
    ">": ">",
    ">=": ">=",
    "<": "<",
    "<=": "<=",
    "==": "=",
    "!=": "<>",
    "is_null": "IS NULL",
    "not_null": "IS NOT NULL",
}

FILL_STRATEGIES = ("mean", "median", "zero", "ffill", "value")
NORMALIZE_METHODS = ("minmax", "zscore")
OUTLIER_ACTIONS = ("flag", "drop", "clip")

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")

#: 内部分页游标列，任何操作都不允许删改它。
RESERVED_COLUMNS = frozenset({"__rid"})


def quote_identifier(name: str) -> str:
    """把标识符安全地放进 SQL。

    DuckDB 用双引号包裹标识符，内部的 ``"`` 需要写成 ``""``。
    同时拒绝控制字符——那类名字只可能来自被污染的文件头。
    """
    if not name or _CONTROL_CHARS.search(name):
        raise ValidationFailedError(
            "列名包含非法字符", field="column", detail={"column": name[:64]}
        )
    return '"' + name.replace('"', '""') + '"'


@dataclass(frozen=True, slots=True)
class ColumnMeta:
    name: str
    type: str

    @property
    def is_numeric(self) -> bool:
        upper = self.type.upper()
        return any(upper.startswith(prefix) for prefix in NUMERIC_TYPES)


@dataclass(frozen=True, slots=True)
class CleaningPlan:
    """一次编辑要执行的 SQL。"""

    #: 以 ``data`` 为源的 CTE 链，最后一条是结果。
    ctes: tuple[str, ...]
    params: tuple[Any, ...]
    #: 最终结果所在的 CTE 名。
    source: str
    summaries: tuple[str, ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def select_sql(self) -> str:
        if not self.ctes:
            return f"SELECT * FROM {self.source}"
        return "WITH " + ",\n     ".join(self.ctes) + f"\nSELECT * FROM {self.source}"


class _Builder:
    """累积 CTE 链。每个操作产出一个新 CTE。"""

    def __init__(self, columns: dict[str, ColumnMeta]) -> None:
        self._columns = columns
        self._ctes: list[str] = []
        self._params: list[Any] = []
        self._summaries: list[str] = []
        self._warnings: list[str] = []
        self._counter = 0
        self._source = "data"

    # ── 辅助 ────────────────────────────────────────────────────
    def _emit(self, body: str) -> str:
        self._counter += 1
        name = f"s{self._counter}"
        self._ctes.append(f"{name} AS ({body})")
        self._source = name
        return name

    def _reserve_cte(self) -> str:
        """占一个 CTE 名字，稍后由调用方填充。"""
        self._counter += 1
        return f"s{self._counter}"

    def _column(self, name: str, *, field_name: str = "column") -> ColumnMeta:
        meta = self._columns.get(name)
        if meta is None:
            raise ValidationFailedError(
                "列不存在",
                field=field_name,
                detail={"column": name, "available": sorted(self._columns)},
                hint="请从现有列中选择；列名区分大小写。",
            )
        return meta

    def _numeric_column(self, name: str, *, field_name: str = "column") -> ColumnMeta:
        meta = self._column(name, field_name=field_name)
        if not meta.is_numeric:
            raise ValidationFailedError(
                "该操作要求数值列",
                field=field_name,
                detail={"column": name, "type": meta.type},
                hint="请先转换列类型，或选择数值列。",
            )
        return meta

    def _editable(self, name: str) -> None:
        if name in RESERVED_COLUMNS:
            raise ValidationFailedError(
                "不能修改内部列",
                field="column",
                detail={"column": name},
                hint="__rid 是分页游标，编辑操作不允许触碰。",
            )

    def _check_choice(
        self, value: str, allowed: tuple[str, ...], *, field_name: str, label: str
    ) -> str:
        if value not in allowed:
            raise ValidationFailedError(
                f"未知的{label}",
                field=field_name,
                detail={field_name: value, "available": list(allowed)},
            )
        return value

    # ── 操作 ────────────────────────────────────────────────────
    def fill_missing(self, column: str, strategy: str, value: float | str | None) -> None:
        meta = self._column(column)
        self._editable(column)
        self._check_choice(strategy, FILL_STRATEGIES, field_name="strategy", label="填充策略")
        target = quote_identifier(column)

        if strategy == "value":
            if value is None:
                raise ValidationFailedError(
                    "fill_missing 使用 value 策略时必须给出 value", field="value"
                )
            replacement = f"CAST(? AS {meta.type})"
            self._params.append(value)
        elif strategy in {"mean", "median"}:
            if not meta.is_numeric:
                raise ValidationFailedError(
                    f"{strategy} 填充只适用于数值列",
                    field="strategy",
                    detail={"column": column, "type": meta.type},
                    hint="文本列请使用 value 或 ffill。",
                )
            aggregate = "avg" if strategy == "mean" else "median"
            replacement = f"(SELECT {aggregate}({target}) FROM {self._source})"
        elif strategy == "zero":
            replacement = f"CAST(0 AS {meta.type})"
        else:  # ffill
            self._emit(
                "SELECT * REPLACE ("
                f"coalesce({target}, last_value({target} IGNORE NULLS) OVER "
                "(ORDER BY __rid ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)) "
                f"AS {target}) FROM {self._source}"
            )
            self._summaries.append(f"对 {column} 做前值填充")
            return

        self._emit(
            f"SELECT * REPLACE (coalesce({target}, {replacement}) AS {target}) FROM {self._source}"
        )
        self._summaries.append(f"对 {column} 做 {strategy} 填充")

    def drop_missing(self, columns: list[str], how: str) -> None:
        self._check_choice(how, ("any", "all"), field_name="how", label="判断方式")
        targets = columns or sorted(name for name in self._columns if name not in RESERVED_COLUMNS)
        for name in targets:
            self._column(name)
            self._editable(name)
        quoted = [quote_identifier(name) for name in targets]
        if how == "all":
            predicate = " AND ".join(f"{item} IS NULL" for item in quoted)
        else:
            predicate = " OR ".join(f"{item} IS NULL" for item in quoted)
        self._emit(f"SELECT * FROM {self._source} WHERE NOT ({predicate})")
        self._summaries.append(
            f"删除 {'、'.join(targets)} 中{'全部' if how == 'all' else '任意'}为空的行"
        )

    def drop_duplicates(self, columns: list[str]) -> None:
        targets = columns or sorted(name for name in self._columns if name not in RESERVED_COLUMNS)
        for name in targets:
            self._column(name)
            self._editable(name)
        partition = ", ".join(quote_identifier(name) for name in targets)
        self._emit(
            "SELECT * EXCLUDE (__rn) FROM (SELECT *, row_number() OVER "
            f"(PARTITION BY {partition} ORDER BY __rid) AS __rn FROM {self._source}) "
            "WHERE __rn = 1"
        )
        self._summaries.append(f"按 {'、'.join(targets)} 去重")

    def filter_rows(self, column: str, operator: str, value: Any, mode: str) -> None:
        self._column(column)
        self._check_choice(mode, ("keep", "drop"), field_name="mode", label="筛选方式")
        target = quote_identifier(column)
        sql_operator = FILTER_OPERATORS.get(operator)
        if sql_operator is None:
            raise ValidationFailedError(
                "不支持的比较运算符",
                field="operator",
                detail={"operator": operator, "available": sorted(FILTER_OPERATORS)},
            )

        if operator in {"is_null", "not_null"}:
            predicate = f"{target} {sql_operator}"
        else:
            if value is None:
                raise ValidationFailedError(f"运算符 {operator} 需要 value", field="value")
            predicate = f"{target} {sql_operator} ?"
            self._params.append(value)

        body = (
            f"SELECT * FROM {self._source} WHERE {predicate}"
            if mode == "keep"
            else f"SELECT * FROM {self._source} WHERE NOT ({predicate})"
        )
        self._emit(body)
        self._summaries.append(
            f"{'保留' if mode == 'keep' else '剔除'}满足「{column} {operator}」的行"
        )

    def rename_column(self, column: str, new_name: str) -> None:
        self._column(column)
        self._editable(column)
        if new_name in self._columns:
            raise ValidationFailedError(
                "目标列名已存在", field="new_name", detail={"new_name": new_name}
            )
        self._emit(
            f"SELECT * RENAME ({quote_identifier(column)} AS {quote_identifier(new_name)}) "
            f"FROM {self._source}"
        )
        self._columns[new_name] = ColumnMeta(new_name, self._columns[column].type)
        del self._columns[column]
        self._summaries.append(f"重命名 {column} → {new_name}")

    def cast_column(self, column: str, target: str) -> None:
        self._column(column)
        self._editable(column)
        sql_type = CAST_TARGETS.get(target.lower())
        if sql_type is None:
            raise ValidationFailedError(
                "不支持的目标类型",
                field="target",
                detail={"target": target, "available": sorted(CAST_TARGETS)},
            )
        name = quote_identifier(column)
        # TRY_CAST：解析失败置空而不是让整条语句报错，用户在缺失率里看得到后果
        self._emit(
            f"SELECT * REPLACE (TRY_CAST({name} AS {sql_type}) AS {name}) FROM {self._source}"
        )
        self._columns[column] = ColumnMeta(column, sql_type)
        self._summaries.append(f"把 {column} 转为 {sql_type}")
        self._warnings.append(f"{column} 转换为 {sql_type} 时无法解析的值会被置空")

    def outliers(
        self,
        columns: list[str],
        method: OutlierMethod,
        action: str,
        factor: float,
    ) -> None:
        self._check_choice(
            method, ("iqr", "zscore", "mad"), field_name="method", label="异常值判定方法"
        )
        self._check_choice(action, OUTLIER_ACTIONS, field_name="action", label="异常值处理方式")
        if factor <= 0 or not factor < 100:
            raise ValidationFailedError(
                "异常值系数必须是 (0, 100) 之间的正数", field="factor", detail={"factor": factor}
            )

        targets = columns or sorted(
            name
            for name, meta in self._columns.items()
            if meta.is_numeric and name not in RESERVED_COLUMNS
        )
        if not targets:
            raise ValidationFailedError(
                "没有可处理的数值列", field="columns", hint="异常值检测只对数值列生效。"
            )
        for name in targets:
            self._numeric_column(name)
            self._editable(name)

        # 统计量与数据是两张表，用 CROSS JOIN 组合；不能把 self._source 直接换成统计量
        stats_name = self._reserve_cte()
        data_source = self._source
        # 统计列全部加 __st_ 前缀：CROSS JOIN 后必须能干净地把它们排除掉，
        # 否则结果表里会莫名其妙多出 q1_0、mu_1 这类列
        stats_columns: list[str] = []
        lower: list[str] = []
        upper: list[str] = []
        if method == "iqr":
            parts = []
            for index, name in enumerate(targets):
                target = quote_identifier(name)
                parts.append(f"quantile_cont({target}, 0.25) AS __st_q1_{index}")
                parts.append(f"quantile_cont({target}, 0.75) AS __st_q3_{index}")
                stats_columns.extend([f"__st_q1_{index}", f"__st_q3_{index}"])
            self._ctes.append(f"{stats_name} AS (SELECT {', '.join(parts)} FROM {data_source})")
            for index in range(len(targets)):
                lower.append(f"__st_q1_{index} - {factor} * (__st_q3_{index} - __st_q1_{index})")
                upper.append(f"__st_q3_{index} + {factor} * (__st_q3_{index} - __st_q1_{index})")
            condition = " OR ".join(
                f"({quote_identifier(name)} < {lower[index]} OR "
                f"{quote_identifier(name)} > {upper[index]})"
                for index, name in enumerate(targets)
            )
        elif method == "zscore":
            parts = []
            for index, name in enumerate(targets):
                target = quote_identifier(name)
                parts.append(f"avg({target}) AS __st_mu_{index}")
                parts.append(f"nullif(stddev_samp({target}), 0) AS __st_sd_{index}")
                stats_columns.extend([f"__st_mu_{index}", f"__st_sd_{index}"])
            self._ctes.append(f"{stats_name} AS (SELECT {', '.join(parts)} FROM {data_source})")
            for index in range(len(targets)):
                lower.append(f"__st_mu_{index} - {factor} * __st_sd_{index}")
                upper.append(f"__st_mu_{index} + {factor} * __st_sd_{index}")
            condition = " OR ".join(
                f"(abs(({quote_identifier(name)} - __st_mu_{index}) / __st_sd_{index}) > {factor})"
                for index, name in enumerate(targets)
            )
        else:  # mad
            parts = []
            for index, name in enumerate(targets):
                target = quote_identifier(name)
                # median(abs(x - median(x))) 是嵌套聚合，不能写在同一个 SELECT 里；
                # 用两个无关联标量子查询分别求中位数与 MAD
                parts.append(f"(SELECT median({target}) FROM {data_source}) AS __st_med_{index}")
                parts.append(
                    "(SELECT median(abs("
                    f"{target} - (SELECT median({target}) FROM {data_source}))) "
                    f"FROM {data_source}) AS __st_mad_{index}"
                )
                stats_columns.extend([f"__st_med_{index}", f"__st_mad_{index}"])
            self._ctes.append(f"{stats_name} AS (SELECT {', '.join(parts)} FROM {data_source})")
            for index in range(len(targets)):
                lower.append(f"__st_med_{index} - {factor} * __st_mad_{index} / 0.6745")
                upper.append(f"__st_med_{index} + {factor} * __st_mad_{index} / 0.6745")
            condition = " OR ".join(
                f"(abs(0.6745 * ({quote_identifier(name)} - __st_med_{index}) / "
                f"nullif(__st_mad_{index}, 0)) > {factor})"
                for index, name in enumerate(targets)
            )

        joined = f"{data_source} CROSS JOIN {stats_name}"
        label = {"iqr": "IQR", "zscore": "Z 分数", "mad": "MAD"}[method]
        excluded = ", ".join(stats_columns)

        if action == "flag":
            # 只投影数据侧的列：CROSS JOIN 会把统计列也带出来
            self._emit(
                f"SELECT {data_source}.*, coalesce(({condition}), false) AS __outlier FROM {joined}"
            )
            self._summaries.append(f"标记 {'、'.join(targets)} 的异常值（{label}，系数 {factor}）")
        elif action == "drop":
            self._emit(
                f"SELECT {data_source}.* FROM {joined} WHERE NOT coalesce(({condition}), false)"
            )
            self._summaries.append(f"删除 {'、'.join(targets)} 的异常行（{label}，系数 {factor}）")
        else:  # clip
            replacements = ", ".join(
                f"CASE WHEN {quote_identifier(name)} < {lower[index]} THEN {lower[index]} "
                f"WHEN {quote_identifier(name)} > {upper[index]} THEN {upper[index]} "
                f"ELSE {quote_identifier(name)} END AS {quote_identifier(name)}"
                for index, name in enumerate(targets)
            )
            self._emit(f"SELECT * EXCLUDE ({excluded}) REPLACE ({replacements}) FROM {joined}")
            self._summaries.append(f"截断 {'、'.join(targets)} 的异常值（{label}，系数 {factor}）")

    def normalize(self, column: str, method: str) -> None:
        self._numeric_column(column)
        self._editable(column)
        self._check_choice(method, NORMALIZE_METHODS, field_name="method", label="归一化方法")
        target = quote_identifier(column)
        data_source = self._source
        stats_name = self._reserve_cte()
        if method == "minmax":
            self._ctes.append(
                f"{stats_name} AS (SELECT min({target}) AS __st_lo, "
                f"max({target}) AS __st_hi FROM {data_source})"
            )
            expression = (
                f"CASE WHEN __st_hi > __st_lo "
                f"THEN ({target} - __st_lo) / (__st_hi - __st_lo) ELSE 0 END"
            )
        else:
            self._ctes.append(
                f"{stats_name} AS (SELECT avg({target}) AS __st_lo, "
                f"nullif(stddev_samp({target}), 0) AS __st_hi FROM {data_source})"
            )
            expression = (
                f"CASE WHEN __st_hi IS NOT NULL THEN ({target} - __st_lo) / __st_hi ELSE 0 END"
            )

        self._emit(
            f"SELECT * EXCLUDE (__st_lo, __st_hi) "
            f"REPLACE (CAST({expression} AS DOUBLE) AS {target}) "
            f"FROM {data_source} CROSS JOIN {stats_name}"
        )
        self._summaries.append(f"对 {column} 做 {method} 归一化")

    # ── 收尾 ────────────────────────────────────────────────────
    def plan(self) -> CleaningPlan:
        return CleaningPlan(
            ctes=tuple(self._ctes),
            params=tuple(self._params),
            source=self._source,
            summaries=tuple(self._summaries),
            warnings=tuple(self._warnings),
        )


_OPERATIONS = (
    "fill_missing",
    "drop_missing",
    "drop_duplicates",
    "filter",
    "rename_column",
    "cast_column",
    "outliers",
    "normalize",
)


def build_plan(columns: list[ColumnMeta], operations: list[dict[str, Any]]) -> CleaningPlan:
    """把一串操作编译成一条 SQL（CTE 链）。"""
    if not operations:
        raise ValidationFailedError("没有要执行的操作", field="operations")

    builder = _Builder({meta.name: meta for meta in columns})
    for index, operation in enumerate(operations):
        kind = str(operation.get("op", ""))
        try:
            if kind == "fill_missing":
                builder.fill_missing(
                    str(operation["column"]), str(operation["strategy"]), operation.get("value")
                )
            elif kind == "drop_missing":
                builder.drop_missing(
                    list(operation.get("columns") or []), str(operation.get("how", "any"))
                )
            elif kind == "drop_duplicates":
                builder.drop_duplicates(list(operation.get("columns") or []))
            elif kind == "filter":
                builder.filter_rows(
                    str(operation["column"]),
                    str(operation["operator"]),
                    operation.get("value"),
                    str(operation.get("mode", "keep")),
                )
            elif kind == "rename_column":
                builder.rename_column(str(operation["column"]), str(operation["new_name"]))
            elif kind == "cast_column":
                builder.cast_column(str(operation["column"]), str(operation["target"]))
            elif kind == "outliers":
                builder.outliers(
                    list(operation.get("columns") or []),
                    str(operation.get("method", "iqr")),  # type: ignore[arg-type]
                    str(operation.get("action", "flag")),
                    float(operation.get("factor", 1.5)),
                )
            elif kind == "normalize":
                builder.normalize(str(operation["column"]), str(operation.get("method", "minmax")))
            else:
                raise ValidationFailedError(
                    "未知的清洗操作",
                    field="operations",
                    detail={"index": index, "op": kind, "available": list(_OPERATIONS)},
                )
        except KeyError as exc:
            raise ValidationFailedError(
                "清洗操作缺少必需字段",
                field="operations",
                detail={"index": index, "op": kind, "missing": str(exc)},
            ) from exc
    return builder.plan()
