"""P1 数据集版本链补充列

把「做了什么」记进版本：``operations`` 保存该版本施加的清洗操作 JSON，
``column_count`` 记录结果列数。有了这两项，任何版本都能被重放，
而不需要为每一步存一份数据快照。

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # SQLite 的 ALTER TABLE 只支持 ADD COLUMN，且新增列必须带默认值或有 server_default
    op.add_column(
        "dataset_version",
        sa.Column("column_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "dataset_version",
        sa.Column("operations", sa.Text(), nullable=False, server_default="[]"),
    )


def downgrade() -> None:
    with op.batch_alter_table("dataset_version") as batch:
        batch.drop_column("operations")
        batch.drop_column("column_count")
