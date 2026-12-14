"""数据集服务：导入、查看、统计、删除（方案 §7）。

职责边界：本层负责**编排**（探测 → 转码 → 落库 → 记元数据 → 清理），
不实现数学，也不直接操作 HTTP。
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from mindmath.config import AppConfig
from mindmath.data.cleaning import ColumnMeta, build_plan
from mindmath.data.duck import DuckDBRegistry
from mindmath.data.importers import ImportCancelledError, plan_import, transcode_to_utf8
from mindmath.errors import ConflictError, NotFoundError, ValidationFailedError
from mindmath.schemas.dataset import (
    ColumnInfo,
    ColumnStatistics,
    DatasetStats,
    DatasetSummary,
    RowsPage,
)
from mindmath.storage import session_scope
from mindmath.storage.repos.datasets import DatasetRepository
from mindmath.worker.pool import JobCancelledError, JobContext

logger = logging.getLogger(__name__)

TABLE = "data"
RID = "__rid"

# 进度分配（合计 1.0）
_P_SNIFF = 0.02
_P_TRANSCODE = 0.63
_P_LOAD = 0.28
_P_FINALIZE = 0.07

_DEFAULT_LIMIT = 200
_MAX_LIMIT = 5000


def _jsonable(value: Any) -> Any:
    """把 DuckDB 返回的 Python 值转为可 JSON 序列化的形式。"""
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    return str(value)


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_scalar(value: Any) -> float | str | None:
    if value is None:
        return None
    if isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, Decimal):
        return float(value)
    return str(value)


class DatasetService:
    """数据集的应用服务。"""

    def __init__(self, cfg: AppConfig, registry: DuckDBRegistry) -> None:
        self._cfg = cfg
        self._registry = registry

    # ── 路径 ────────────────────────────────────────────────────
    def dataset_path(self, dataset_id: str) -> Path:
        return self._cfg.datasets_dir / f"{dataset_id}.duckdb"

    # ── 导入 ────────────────────────────────────────────────────
    def import_upload(
        self,
        *,
        staging_path: Path,
        filename: str,
        size_bytes: int,
        ctx: JobContext,
    ) -> dict[str, Any]:
        """把暂存的原始文件导入为一个数据集。在作业线程中执行。"""
        if size_bytes <= 0:
            raise ValidationFailedError("文件为空", field="file", hint="请选择一个非空文件。")
        if size_bytes > self._cfg.max_import_bytes:
            raise ValidationFailedError(
                "文件超过单次导入上限",
                field="file",
                detail={"size_bytes": size_bytes, "limit": size_bytes},
                hint=f"当前上限为 {self._cfg.max_import_bytes // 1024**3} GB。",
            )

        dataset_id = uuid.uuid4().hex
        db_path = self.dataset_path(dataset_id)
        csv_path = self._cfg.staging_dir / f"{dataset_id}.utf8.csv"

        ctx.report(_P_SNIFF, "探测编码与分隔符")
        with staging_path.open("rb") as handle:
            sample = handle.read(64 * 1024)
        plan = plan_import(sample)
        ctx.check_cancelled()

        warnings: list[str] = []
        if plan.encoding not in {"utf-8", "utf-8-sig"}:
            warnings.append(f"源文件编码为 {plan.encoding.upper()}，已转码为 UTF-8")

        ctx.report(_P_SNIFF + 0.01, f"转码中（{plan.encoding}）")
        try:
            transcode_to_utf8(
                staging_path,
                csv_path,
                plan.encoding,
                total_bytes=size_bytes,
                on_progress=lambda fraction: ctx.report(
                    _P_SNIFF + 0.01 + fraction * _P_TRANSCODE, "转码中"
                ),
                is_cancelled=lambda: ctx.is_cancelled,
            )
        except ImportCancelledError as exc:
            _unlink(csv_path)
            raise JobCancelledError(str(exc)) from exc

        ctx.check_cancelled()
        ctx.report(_P_SNIFF + 0.01 + _P_TRANSCODE, "写入 DuckDB")

        row_count = 0
        column_count = 0
        try:
            row_count, column_count, load_warnings = self._load_into_duckdb(
                db_path, csv_path, plan.delimiter, ctx
            )
            warnings.extend(load_warnings)
        finally:
            _unlink(csv_path)

        ctx.report(_P_SNIFF + _P_TRANSCODE + _P_LOAD, "记录元数据")
        try:
            with session_scope() as session:
                DatasetRepository.create(
                    session,
                    dataset_id=dataset_id,
                    name=Path(filename).stem or dataset_id,
                    original_filename=filename,
                    size_bytes=size_bytes,
                    row_count=row_count,
                    column_count=column_count,
                    encoding=plan.encoding,
                    delimiter=plan.delimiter,
                    warnings=json.dumps(warnings, ensure_ascii=False),
                )
        except Exception:
            # 元数据写入失败则整体回滚：删掉已建好的数据集文件，避免孤儿
            self._registry.close(db_path)
            _unlink(db_path)
            raise

        ctx.report(1.0, "导入完成")
        logger.info(
            "导入完成: %s (%s) rows=%d cols=%d encoding=%s",
            dataset_id,
            filename,
            row_count,
            column_count,
            plan.encoding,
        )
        return {
            "dataset_id": dataset_id,
            "row_count": row_count,
            "column_count": column_count,
            "encoding": plan.encoding,
            "delimiter": plan.delimiter,
            "warnings": warnings,
        }

    def _load_into_duckdb(
        self,
        db_path: Path,
        csv_path: Path,
        delimiter: str,
        ctx: JobContext,
    ) -> tuple[int, int, list[str]]:
        """建表并返回（行数, 列数, 告警）。"""
        session = self._registry.session(db_path)
        warnings: list[str] = []
        connection = session.connection
        with session.lock:
            # 单线程读入，保证 row_number() 与文件行序一致（DuckDB 并行时 OVER () 无序）
            connection.execute("SET threads=1")
            try:
                base = (
                    "CREATE OR REPLACE TABLE data AS SELECT "
                    "row_number() OVER () - 1 AS __rid, * FROM read_csv("
                    "?, delim=?, auto_detect=true, sample_size=200000{extra})"
                )
                try:
                    connection.execute(base.format(extra=""), [str(csv_path), delimiter])
                except duckdb.Error as exc:
                    logger.warning("严格解析失败，改用宽松模式重试: %s", exc)
                    warnings.append("原始文件存在列数不一致的行，这些行已被跳过")
                    connection.execute(
                        base.format(extra=", ignore_errors=true, null_padding=true"),
                        [str(csv_path), delimiter],
                    )
                ctx.check_cancelled()
                ctx.report(_P_SNIFF + 0.01 + _P_TRANSCODE + _P_LOAD * 0.8, "统计行数")
                rows = connection.execute("SELECT count(*) FROM data").fetchone()
                row_count = int(rows[0]) if rows else 0
                described = connection.execute("DESCRIBE data").fetchall()
                column_count = max(len(described) - 1, 0)  # 扣除 __rid
            finally:
                connection.execute(f"SET threads={self._cfg.duck_threads}")
        return row_count, column_count, warnings

    # ── 查询 ────────────────────────────────────────────────────
    def list_datasets(self) -> list[DatasetSummary]:
        with session_scope() as session:
            datasets = DatasetRepository.list_all(session)
            return [self._to_summary(item) for item in datasets]

    def get_dataset(self, dataset_id: str) -> DatasetSummary:
        with session_scope() as session:
            dataset = DatasetRepository.get(session, dataset_id)
            if dataset is None:
                raise NotFoundError("数据集不存在", detail={"dataset_id": dataset_id})
            return self._to_summary(dataset)

    def describe(self, dataset_id: str) -> list[ColumnInfo]:
        self.get_dataset(dataset_id)  # 存在性校验
        session = self._registry.session(self.dataset_path(dataset_id))
        with session.lock:
            rows = session.connection.execute(f"DESCRIBE {TABLE}").fetchall()
        return [
            ColumnInfo(name=str(row[0]), type=str(row[1]), hidden=str(row[0]) == RID)
            for row in rows
        ]

    def read_rows(
        self,
        dataset_id: str,
        *,
        limit: int = _DEFAULT_LIMIT,
        after_rid: int | None = None,
    ) -> RowsPage:
        summary = self.get_dataset(dataset_id)
        limit = max(1, min(limit, _MAX_LIMIT))
        session = self._registry.session(self.dataset_path(dataset_id))
        with session.lock:
            described = session.connection.execute(f"DESCRIBE {TABLE}").fetchall()
            names = [str(row[0]) for row in described]
            # 始终使用静态 SQL 字面量：表名与列名是模块常量，取值一律走占位符。
            # 不用字符串拼接谓词，既消除注入面，也让查询计划可缓存。
            if after_rid is None:
                sql = "SELECT * FROM data ORDER BY __rid LIMIT ?"
                params: list[object] = [limit]
            else:
                sql = "SELECT * FROM data WHERE __rid > ? ORDER BY __rid LIMIT ?"
                params = [after_rid, limit]
            raw_rows = session.connection.execute(sql, params).fetchall()

        rows = [dict(zip(names, (_jsonable(v) for v in row), strict=True)) for row in raw_rows]
        next_cursor: int | None = None
        if len(rows) == limit and rows:
            last = rows[-1].get(RID)
            next_cursor = int(last) if isinstance(last, int | float) else None

        return RowsPage(
            rows=rows,
            columns=[
                ColumnInfo(name=str(row[0]), type=str(row[1]), hidden=str(row[0]) == RID)
                for row in described
            ],
            next_after_rid=next_cursor,
            total_rows=summary.row_count,
            version=summary.version,
        )

    def stats(self, dataset_id: str) -> DatasetStats:
        summary = self.get_dataset(dataset_id)
        session = self._registry.session(self.dataset_path(dataset_id))
        with session.lock:
            rows = session.connection.execute(f"SUMMARIZE {TABLE}").fetchall()

        columns: list[ColumnStatistics] = []
        for row in rows:
            name = str(row[0])
            if name == RID:
                continue
            unique_raw = _to_float(row[4])
            columns.append(
                ColumnStatistics(
                    name=name,
                    type=str(row[1]),
                    minimum=_to_scalar(row[2]),
                    maximum=_to_scalar(row[3]),
                    approx_unique=int(unique_raw) if unique_raw is not None else None,
                    average=_to_float(row[5]),
                    stddev=_to_float(row[6]),
                    q25=_to_float(row[7]),
                    q50=_to_float(row[8]),
                    q75=_to_float(row[9]),
                    count=int(row[10]) if row[10] is not None else None,
                    null_percentage=_to_float(row[11]),
                )
            )
        return DatasetStats(dataset_id=dataset_id, row_count=summary.row_count, columns=columns)

    # ── 删除 ────────────────────────────────────────────────────
    def delete(self, dataset_id: str) -> None:
        with session_scope() as session:
            if not DatasetRepository.delete(session, dataset_id):
                raise NotFoundError("数据集不存在", detail={"dataset_id": dataset_id})
        # 必须先关闭连接再删文件：Windows 上句柄未释放时 unlink 会失败
        db_path = self.dataset_path(dataset_id)
        self._registry.close(db_path)
        _unlink(db_path)
        for suffix in ("-wal", ".wal"):
            _unlink(db_path.with_name(db_path.name + suffix))
        logger.info("已删除数据集: %s", dataset_id)

    # ── 编辑 / 清洗 ──────────────────────────────────────────────
    def apply_edits(
        self,
        dataset_id: str,
        *,
        base_version: int,
        operations: list[dict[str, Any]],
        message: str = "",
    ) -> dict[str, Any]:
        """在 ``data`` 表上原子地应用一批清洗操作，并产生新版本。

        并发控制是乐观的：``base_version`` 与当前版本不一致时返回 409，
        而不是把两次编辑悄悄叠加——后者会让用户看到的与预期完全不同。
        """
        summary = self.get_dataset(dataset_id)
        if int(summary.version) != int(base_version):
            raise ConflictError(
                "数据集已被修改",
                detail={
                    "expected_version": int(base_version),
                    "current_version": int(summary.version),
                    "dataset_id": dataset_id,
                },
                hint="请刷新后基于最新版本重新提交。",
            )

        db_path = self.dataset_path(dataset_id)
        session = self._registry.session(db_path)
        with session.lock:
            described = session.connection.execute(f"DESCRIBE {TABLE}").fetchall()
            columns = [ColumnMeta(name=str(row[0]), type=str(row[1])) for row in described]
            result = build_plan(columns, operations)

            connection = session.connection
            connection.execute("BEGIN TRANSACTION")
            try:
                # 先建到临时表：任何一步失败都不会影响现有 data 表
                connection.execute(
                    f"CREATE OR REPLACE TABLE __edit AS {result.select_sql()}",
                    list(result.params),
                )
                counted = connection.execute("SELECT count(*) FROM __edit").fetchone()
                row_count = int(counted[0]) if counted else 0
                edited = connection.execute("DESCRIBE __edit").fetchall()
                # 与导入保持一致：column_count 统计的是用户列，不含内部 __rid
                column_count = len(edited) - 1
                connection.execute(f"DROP TABLE {TABLE}")
                connection.execute("ALTER TABLE __edit RENAME TO data")
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

        try:
            with session_scope() as db:
                dataset = DatasetRepository.get(db, dataset_id)
                if dataset is None:
                    raise NotFoundError("数据集不存在", detail={"dataset_id": dataset_id})
                if int(dataset.version) != int(base_version):
                    # 元数据在写入窗口内被改动：回滚语义无法覆盖已写入的 DuckDB 文件，
                    # 因此这里明确报冲突，让用户刷新后重新提交
                    raise ConflictError(
                        "数据集在编辑过程中被修改",
                        detail={"expected_version": int(base_version)},
                        hint="请刷新后重新提交。",
                    )
                DatasetRepository.record_version(
                    db,
                    dataset,
                    kind="edit",
                    summary=message or "；".join(result.summaries),
                    row_count=row_count,
                    column_count=column_count,
                    operations=json.dumps(operations, ensure_ascii=False),
                )
                new_version = int(dataset.version)
        except Exception:
            logger.exception("编辑后写入版本记录失败，数据已变更: %s", dataset_id)
            raise

        logger.info(
            "数据集编辑完成: %s v%d -> v%d (%d 行)",
            dataset_id,
            base_version,
            new_version,
            row_count,
        )
        return {
            "dataset_id": dataset_id,
            "version": new_version,
            "row_count": row_count,
            "column_count": column_count,
            "rows_before": int(summary.row_count),
            "columns_before": int(summary.column_count),
            "summaries": list(result.summaries),
            "warnings": list(result.warnings),
        }

    def list_versions(self, dataset_id: str) -> list[dict[str, Any]]:
        """版本链（最新在前）。"""
        self.get_dataset(dataset_id)
        with session_scope() as session:
            versions = DatasetRepository.list_versions(session, dataset_id)
            return [
                {
                    "version": int(item.version),
                    "kind": str(item.kind),
                    "summary": str(item.summary),
                    "row_count": int(item.row_count),
                    "column_count": int(item.column_count),
                    "created_at": item.created_at.isoformat() if item.created_at else None,
                }
                for item in versions
            ]

    # ── 内部 ────────────────────────────────────────────────────
    @staticmethod
    def _to_summary(dataset: Any) -> DatasetSummary:
        try:
            warnings = json.loads(dataset.warnings or "[]")
        except json.JSONDecodeError:
            warnings = []
        return DatasetSummary(
            id=str(dataset.id),
            name=str(dataset.name),
            original_filename=str(dataset.original_filename),
            size_bytes=int(dataset.size_bytes),
            row_count=int(dataset.row_count),
            column_count=int(dataset.column_count),
            encoding=str(dataset.encoding),
            delimiter=str(dataset.delimiter),
            version=int(dataset.version),
            status=str(dataset.status),
            warnings=[str(item) for item in warnings] if isinstance(warnings, list) else [],
            created_at=dataset.created_at,
        )


def _unlink(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.debug("删除临时文件失败: %s", path, exc_info=True)
