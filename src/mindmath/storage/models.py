"""ORM 模型。

P0 期只有一张 ``app_meta``（键值对），用于存放需要跨启动保留的少量状态。
业务表（dataset / view / equation / ml_model / job）在 P1–P4 逐期加入，
每次新增都配一条 Alembic 迁移。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """所有模型的基类。"""


class AppMeta(Base):
    """整库级别的键值配置。"""

    __tablename__ = "app_meta"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(4096), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
