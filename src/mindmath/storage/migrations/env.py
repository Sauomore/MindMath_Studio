"""Alembic 运行环境。

不读取外部 ``alembic.ini``——配置由 ``storage/db.py`` 以代码方式注入，
这样在 PyInstaller 冻结环境中也能找到迁移脚本。
"""

from __future__ import annotations

import contextlib
import logging
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from mindmath.storage.models import Base

logger = logging.getLogger(__name__)

config = context.config

if config.config_file_name is not None:  # pragma: no cover - 代码路径下通常为 None
    # 由代码路径注入配置时没有 ini 文件，fileConfig 失败属预期情况。
    with contextlib.suppress(Exception):
        fileConfig(config.config_file_name)
        logger.debug("已从 %s 加载日志配置", config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,  # SQLite 的 ALTER 需要 batch 模式
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
