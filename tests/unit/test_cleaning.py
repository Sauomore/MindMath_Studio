"""清洗 SQL 构造器（方案 §7.4）。

重点不是「能跑」，而是：

1. **每个操作只改它该改的东西**——列数、顺序、未涉及的列都必须原样保留；
2. **列名与取值都不进 SQL 文本**，注入用例必须被拒绝或安全转义；
3. **异常值的 flag 与 drop 分离**：flag 不删数据。
"""

from __future__ import annotations

import duckdb
import pytest

from mindmath.data.cleaning import ColumnMeta, build_plan, quote_identifier
from mindmath.errors import ValidationFailedError


@pytest.fixture
def con() -> duckdb.DuckDBPyConnection:
    connection = duckdb.connect(":memory:")
    connection.execute(
        """
        CREATE TABLE data AS SELECT * FROM (VALUES
          (0, 20.0, '正常', 1.0),
          (1, 21.0, '正常', NULL),
          (2, NULL, '异常', 3.0),
          (3, 21.0, '正常', 4.0),
          (4, 1000.0, '异常', 5.0),
          (5, 21.5, '正常', 6.0)
        ) v(__rid, tem, res, note)
        """
    )
    return connection


COLUMNS = [
    ColumnMeta("__rid", "BIGINT"),
    ColumnMeta("tem", "DOUBLE"),
    ColumnMeta("res", "VARCHAR"),
    ColumnMeta("note", "DOUBLE"),
]


def run(con: duckdb.DuckDBPyConnection, operations: list[dict]) -> tuple[list[str], list[tuple]]:
    plan = build_plan(COLUMNS, operations)
    cursor = con.execute(plan.select_sql(), list(plan.params))
    names = [description[0] for description in cursor.description or []]
    return names, cursor.fetchall()


# ── 列名安全 ────────────────────────────────────────────────────
def test_quote_identifier_escapes_double_quote() -> None:
    assert quote_identifier('a"b') == '"a""b"'


def test_quote_identifier_rejects_control_chars() -> None:
    with pytest.raises(ValidationFailedError):
        quote_identifier("bad\x00name")


def test_sql_injection_in_value_is_parameterised(con: duckdb.DuckDBPyConnection) -> None:
    """取值走占位符：即便塞进 SQL 片段也只是一个字符串常量。"""
    names, rows = run(
        con, [{"op": "filter", "column": "res", "operator": "==", "value": "正常' OR 1=1 --"}]
    )
    assert rows == []
    assert names[:4] == ["__rid", "tem", "res", "note"]


def test_unknown_column_is_rejected() -> None:
    with pytest.raises(ValidationFailedError) as exc:
        build_plan(COLUMNS, [{"op": "fill_missing", "column": "nope", "strategy": "zero"}])
    assert exc.value.code == "VALIDATION_FAILED"


def test_unknown_operation_is_rejected() -> None:
    with pytest.raises(ValidationFailedError) as exc:
        build_plan(COLUMNS, [{"op": "rm_rf"}])
    assert "清洗操作" in exc.value.message


def test_reserved_column_cannot_be_edited() -> None:
    with pytest.raises(ValidationFailedError):
        build_plan(COLUMNS, [{"op": "rename_column", "column": "__rid", "new_name": "id"}])


# ── 缺失值 ──────────────────────────────────────────────────────
def test_fill_missing_with_mean(con: duckdb.DuckDBPyConnection) -> None:
    names, rows = run(con, [{"op": "fill_missing", "column": "tem", "strategy": "mean"}])
    assert names == ["__rid", "tem", "res", "note"]
    filled = dict(zip([row[0] for row in rows], [row[1] for row in rows], strict=True))
    assert filled[2] is not None
    assert all(value is not None for value in filled.values())


def test_fill_missing_with_value(con: duckdb.DuckDBPyConnection) -> None:
    _, rows = run(
        con, [{"op": "fill_missing", "column": "tem", "strategy": "value", "value": -1.0}]
    )
    assert {row[0]: row[1] for row in rows}[2] == pytest.approx(-1.0)


def test_fill_missing_ffill_uses_previous_row(con: duckdb.DuckDBPyConnection) -> None:
    _, rows = run(con, [{"op": "fill_missing", "column": "note", "strategy": "ffill"}])
    notes = {row[0]: row[3] for row in rows}
    # __rid=1 的 note 为空，应沿用 __rid=0 的 1.0
    assert float(notes[1]) == pytest.approx(1.0)


def test_fill_missing_mean_on_text_column_is_rejected() -> None:
    with pytest.raises(ValidationFailedError) as exc:
        build_plan(COLUMNS, [{"op": "fill_missing", "column": "res", "strategy": "mean"}])
    assert "数值列" in exc.value.message


def test_fill_missing_value_requires_a_value() -> None:
    with pytest.raises(ValidationFailedError):
        build_plan(COLUMNS, [{"op": "fill_missing", "column": "tem", "strategy": "value"}])


def test_drop_missing_any(con: duckdb.DuckDBPyConnection) -> None:
    _, rows = run(con, [{"op": "drop_missing", "columns": ["tem"], "how": "any"}])
    assert [row[0] for row in rows] == [0, 1, 3, 4, 5]


def test_drop_missing_all(con: duckdb.DuckDBPyConnection) -> None:
    """两列都为空才删：没有任何一行满足，所以行数不变。"""
    _, rows = run(con, [{"op": "drop_missing", "columns": ["tem", "note"], "how": "all"}])
    assert len(rows) == 6


# ── 去重与筛选 ──────────────────────────────────────────────────
def test_drop_duplicates_keeps_first_row(con: duckdb.DuckDBPyConnection) -> None:
    _, rows = run(con, [{"op": "drop_duplicates", "columns": ["tem"]}])
    rids = [row[0] for row in rows]
    assert rids == [0, 1, 2, 4, 5], "重复的 21.0 只保留 __rid 最小的那一行"


def test_drop_duplicates_output_has_no_helper_column(con: duckdb.DuckDBPyConnection) -> None:
    names, _ = run(con, [{"op": "drop_duplicates", "columns": ["tem"]}])
    assert "__rn" not in names


def test_filter_keep_and_drop_are_complementary(con: duckdb.DuckDBPyConnection) -> None:
    """keep 与 drop 互补**但不覆盖 NULL 行**——SQL 的三值逻辑。

    ``tem`` 为 NULL 的行既不满足 ``tem > 20.5``，也不满足它的否定，
    因此两边都不出现。这是标准 SQL 语义，不是缺陷；界面需要据此提示用户
    「还有一个 NULL 行没被任何一侧匹配到」。
    """
    _, kept = run(con, [{"op": "filter", "column": "tem", "operator": ">", "value": 20.5}])
    _, dropped = run(
        con, [{"op": "filter", "column": "tem", "operator": ">", "value": 20.5, "mode": "drop"}]
    )
    kept_ids = {row[0] for row in kept}
    dropped_ids = {row[0] for row in dropped}
    assert kept_ids & dropped_ids == set(), "同一个行不能同时出现在两侧"
    assert kept_ids | dropped_ids == {0, 1, 3, 4, 5}
    assert 2 not in kept_ids | dropped_ids, "NULL 行不参与比较"


def test_filter_is_null(con: duckdb.DuckDBPyConnection) -> None:
    _, rows = run(con, [{"op": "filter", "column": "tem", "operator": "is_null"}])
    assert [row[0] for row in rows] == [2]


def test_filter_rejects_unknown_operator() -> None:
    with pytest.raises(ValidationFailedError):
        build_plan(COLUMNS, [{"op": "filter", "column": "tem", "operator": "like", "value": 1}])


# ── 结构变更 ────────────────────────────────────────────────────
def test_rename_column(con: duckdb.DuckDBPyConnection) -> None:
    names, rows = run(con, [{"op": "rename_column", "column": "res", "new_name": "状态"}])
    assert "状态" in names
    assert "res" not in names
    assert len(rows) == 6


def test_rename_to_existing_name_is_rejected() -> None:
    with pytest.raises(ValidationFailedError) as exc:
        build_plan(COLUMNS, [{"op": "rename_column", "column": "res", "new_name": "tem"}])
    assert "已存在" in exc.value.message


def test_cast_column_reports_target_type(con: duckdb.DuckDBPyConnection) -> None:
    names, _ = run(con, [{"op": "cast_column", "column": "note", "target": "varchar"}])
    assert names == ["__rid", "tem", "res", "note"]


def test_cast_column_rejects_unknown_target() -> None:
    with pytest.raises(ValidationFailedError):
        build_plan(COLUMNS, [{"op": "cast_column", "column": "note", "target": "geometry"}])


# ── 异常值 ──────────────────────────────────────────────────────
def test_outliers_flag_does_not_remove_rows(con: duckdb.DuckDBPyConnection) -> None:
    """flag 只加标记列：行数不变，这是「标记与删除分离」的直接证据。"""
    names, rows = run(con, [{"op": "outliers", "columns": ["tem"], "action": "flag"}])
    assert len(rows) == 6
    assert "__outlier" in names
    flagged = {row[0] for row in rows if row[-1]}
    assert 4 in flagged, "1000.0 应被标记为异常"


def test_outliers_flag_does_not_leak_stats_columns(con: duckdb.DuckDBPyConnection) -> None:
    names, _ = run(con, [{"op": "outliers", "columns": ["tem"], "action": "flag"}])
    assert names == ["__rid", "tem", "res", "note", "__outlier"]


def test_outliers_drop_removes_rows(con: duckdb.DuckDBPyConnection) -> None:
    names, rows = run(con, [{"op": "outliers", "columns": ["tem"], "action": "drop"}])
    assert 4 not in {row[0] for row in rows}
    assert names == ["__rid", "tem", "res", "note"]


def test_outliers_clip_bounds_values(con: duckdb.DuckDBPyConnection) -> None:
    names, rows = run(con, [{"op": "outliers", "columns": ["tem"], "action": "clip"}])
    assert names == ["__rid", "tem", "res", "note"]
    values = {row[0]: row[1] for row in rows}
    assert float(values[4]) < 1000.0, "极值应被截断"


def test_outliers_zscore_and_mad_run(con: duckdb.DuckDBPyConnection) -> None:
    for method in ("zscore", "mad"):
        _, rows = run(
            con, [{"op": "outliers", "columns": ["tem"], "method": method, "action": "drop"}]
        )
        assert 4 not in {row[0] for row in rows}, f"{method} 未识别出极端值"


def test_outliers_on_text_column_is_rejected() -> None:
    with pytest.raises(ValidationFailedError):
        build_plan(COLUMNS, [{"op": "outliers", "columns": ["res"], "action": "flag"}])


def test_outliers_factor_must_be_positive() -> None:
    with pytest.raises(ValidationFailedError):
        build_plan(COLUMNS, [{"op": "outliers", "columns": ["tem"], "factor": 0}])


# ── 归一化 ──────────────────────────────────────────────────────
def test_normalize_minmax_scales_to_unit_interval(con: duckdb.DuckDBPyConnection) -> None:
    names, rows = run(con, [{"op": "normalize", "column": "tem", "method": "minmax"}])
    assert names == ["__rid", "tem", "res", "note"], "统计列不得泄漏进结果"
    values = [row[1] for row in rows if row[1] is not None]
    assert min(values) == pytest.approx(0.0)
    assert max(values) == pytest.approx(1.0)


def test_normalize_zscore_centres_on_zero(con: duckdb.DuckDBPyConnection) -> None:
    _, rows = run(con, [{"op": "normalize", "column": "tem", "method": "zscore"}])
    values = [float(row[1]) for row in rows if row[1] is not None]
    assert abs(sum(values) / len(values)) < 1e-9


def test_normalize_rejects_text_column() -> None:
    with pytest.raises(ValidationFailedError):
        build_plan(COLUMNS, [{"op": "normalize", "column": "res"}])


# ── 链式 ────────────────────────────────────────────────────────
def test_chained_operations_keep_column_layout(con: duckdb.DuckDBPyConnection) -> None:
    """三步串联后列集合必须与最初一致——中间步骤的统计列不能残留。"""
    names, rows = run(
        con,
        [
            {"op": "fill_missing", "column": "tem", "strategy": "mean"},
            {"op": "outliers", "columns": ["tem"], "method": "zscore", "action": "drop"},
            {"op": "normalize", "column": "tem", "method": "zscore"},
        ],
    )
    assert names == ["__rid", "tem", "res", "note"]
    assert len(rows) < 6


def test_empty_operation_list_is_rejected() -> None:
    with pytest.raises(ValidationFailedError):
        build_plan(COLUMNS, [])
