"""存储层：迁移、版本号与可重复初始化。"""

from __future__ import annotations

from mindmath.storage import get_schema_revision, init_storage, session_scope
from mindmath.storage.models import AppMeta

# 迁移头版本。新增迁移时必须同步更新——这是一个有意的「变更提醒」。
EXPECTED_SCHEMA = 3


def test_migration_creates_schema(cfg) -> None:
    assert init_storage(cfg) == EXPECTED_SCHEMA
    assert cfg.paths.db_file.is_file()


def test_init_is_idempotent(cfg) -> None:
    first = init_storage(cfg)
    second = init_storage(cfg)
    assert first == second == EXPECTED_SCHEMA


def test_schema_revision_readable(cfg) -> None:
    init_storage(cfg)
    assert get_schema_revision() == EXPECTED_SCHEMA


def test_session_roundtrip(cfg) -> None:
    init_storage(cfg)
    with session_scope() as session:
        session.add(AppMeta(key="theme", value="dark"))
    with session_scope() as session:
        row = session.get(AppMeta, "theme")
        assert row is not None
        assert row.value == "dark"


def test_migration_creates_backup_on_second_run(cfg) -> None:
    init_storage(cfg)
    init_storage(cfg)
    backups = list(cfg.paths.root.glob("workspace.sqlite3.bak-*"))
    assert backups, "第二次迁移前应自动备份数据库（§10.6 步骤 1）"
