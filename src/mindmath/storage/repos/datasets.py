"""数据集仓储。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from mindmath.storage.models import Dataset, DatasetVersion

__all__ = ["DatasetRepository"]


class DatasetRepository:
    """数据集的持久化访问。所有方法都接受外部事务的 Session。"""

    @staticmethod
    def create(
        session: Session,
        *,
        dataset_id: str,
        name: str,
        original_filename: str,
        size_bytes: int,
        row_count: int,
        column_count: int,
        encoding: str,
        delimiter: str,
        warnings: str = "[]",
    ) -> Dataset:
        dataset = Dataset(
            id=dataset_id,
            name=name,
            original_filename=original_filename,
            size_bytes=size_bytes,
            row_count=row_count,
            column_count=column_count,
            encoding=encoding,
            delimiter=delimiter,
            version=1,
            status="ready",
            warnings=warnings,
        )
        session.add(dataset)
        session.add(
            DatasetVersion(
                dataset_id=dataset_id,
                version=1,
                kind="import",
                summary=f"导入 {original_filename}",
                row_count=row_count,
                column_count=column_count,
            )
        )
        session.flush()
        return dataset

    @staticmethod
    def get(session: Session, dataset_id: str) -> Dataset | None:
        statement = (
            select(Dataset).where(Dataset.id == dataset_id).options(selectinload(Dataset.versions))
        )
        return session.execute(statement).scalar_one_or_none()

    @staticmethod
    def list_all(session: Session) -> list[Dataset]:
        statement = select(Dataset).order_by(Dataset.created_at.desc())
        return list(session.execute(statement).scalars().all())

    @staticmethod
    def delete(session: Session, dataset_id: str) -> bool:
        # 用 ORM 的批量 delete：返回受影响行数（int），比解析 CursorResult 更明确
        removed = (
            session.query(Dataset)
            .filter(Dataset.id == dataset_id)
            .delete(synchronize_session=False)
        )
        return bool(removed)

    @staticmethod
    def list_versions(session: Session, dataset_id: str) -> list[DatasetVersion]:
        statement = (
            select(DatasetVersion)
            .where(DatasetVersion.dataset_id == dataset_id)
            .order_by(DatasetVersion.version.desc())
        )
        return list(session.execute(statement).scalars().all())

    @staticmethod
    def record_version(
        session: Session,
        dataset: Dataset,
        *,
        kind: str,
        summary: str,
        row_count: int,
        column_count: int,
        operations: str = "[]",
    ) -> DatasetVersion:
        """把数据集版本 +1 并追加一条版本记录。"""
        dataset.version = int(dataset.version) + 1
        dataset.row_count = row_count
        dataset.column_count = column_count
        version = DatasetVersion(
            dataset_id=str(dataset.id),
            version=int(dataset.version),
            kind=kind,
            summary=summary[:512],
            row_count=row_count,
            column_count=column_count,
            operations=operations,
        )
        session.add(version)
        session.flush()
        return version
