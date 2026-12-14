"""引擎、会话与迁移执行。

设计要点：

- SQLite 使用 WAL 模式 + 外键约束（每条连接都要打开 ``foreign_keys``）。
- ``check_same_thread=False`` 配合显式会话作用域，供作业线程池使用。
- 迁移在执行前**自动备份**数据库文件（方案 §10.6 步骤 1）。
"""

from __future__ import annotations

import logging
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from mindmath.config import AppConfig

logger = logging.getLogger(__name__)

_MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


def _apply_sqlite_pragmas(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn: Any, _record: Any) -> None:
        cursor = dbapi_conn.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA synchronous=NORMAL")
        finally:
            cursor.close()


def make_engine(db_file: Path) -> Engine:
    engine = create_engine(
        f"sqlite+pysqlite:///{db_file.as_posix()}",
        future=True,
        connect_args={"check_same_thread": False},
    )
    _apply_sqlite_pragmas(engine)
    return engine


def _alembic_config(db_file: Path) -> AlembicConfig:
    """用代码构造 Alembic 配置，避免依赖外部 ini 文件（打包友好）。"""
    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(_MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", f"sqlite+pysqlite:///{db_file.as_posix()}")
    cfg.attributes["configure_logger"] = False
    return cfg


def _backup(db_file: Path) -> Path | None:
    if not db_file.exists() or db_file.stat().st_size == 0:
        return None
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    target = db_file.with_name(f"{db_file.name}.bak-{stamp}")
    shutil.copy2(db_file, target)
    logger.info("数据库迁移前已备份: %s", target.name)
    return target


def init_storage(cfg: AppConfig) -> int:
    """打开数据库并升级到最新 schema。返回迁移后的 schema 版本（0 表示失败）。

    迁移失败时不抛异常，而是记录日志并返回 0——应用随后以只读诊断模式运行，
    而不是直接崩溃（方案 §10.6 步骤 2）。
    """
    global _engine, _factory

    db_file = cfg.paths.db_file
    db_file.parent.mkdir(parents=True, exist_ok=True)

    _engine = make_engine(db_file)
    _factory = sessionmaker(bind=_engine, expire_on_commit=False, class_=Session)

    try:
        _backup(db_file)
        command.upgrade(_alembic_config(db_file), "head")
    except Exception:
        logger.exception("数据库迁移失败，将以只读诊断模式继续运行")
        return 0

    return get_schema_revision(_engine)


def get_engine() -> Engine:
    if _engine is None:
        raise RuntimeError("存储层尚未初始化，请先调用 init_storage()")
    return _engine


def get_schema_revision(engine: Engine | None = None) -> int:
    """读取 alembic 版本号并归一化为整数（``0001`` → 1）。

    无版本表或读取失败时返回 0。
    """
    eng = engine or _engine
    if eng is None:
        return 0
    try:
        with eng.connect() as conn:
            row = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()
    except Exception:
        return 0
    if row is None:
        return 0
    digits = "".join(ch for ch in str(row[0]) if ch.isdigit())
    return int(digits) if digits else 0


@contextmanager
def session_scope() -> Iterator[Session]:
    """事务性会话作用域：正常提交，异常回滚。"""
    if _factory is None:
        raise RuntimeError("存储层尚未初始化，请先调用 init_storage()")
    session = _factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
