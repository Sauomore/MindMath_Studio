"""数据集端点（§8.2）。"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Query, UploadFile, status

from mindmath.api.deps import get_config, get_dataset_service, get_job_pool
from mindmath.config import AppConfig
from mindmath.errors import ValidationFailedError
from mindmath.schemas.dataset import (
    ColumnInfo,
    DatasetStats,
    DatasetSummary,
    ImportAccepted,
    RowsPage,
)
from mindmath.schemas.edit import ColumnVersionOut, DatasetEditRequest, DatasetEditResult
from mindmath.services.dataset_service import DatasetService
from mindmath.worker.pool import JobContext, JobPool

router = APIRouter(tags=["datasets"])

_UPLOAD_CHUNK = 1024 * 1024


@router.post(
    "/datasets/import",
    response_model=ImportAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="导入 CSV/TSV（异步作业）",
)
async def import_dataset(
    file: Annotated[UploadFile, File(description="要导入的 CSV/TSV 文件")],
    cfg: Annotated[AppConfig, Depends(get_config)],
    service: Annotated[DatasetService, Depends(get_dataset_service)],
    pool: Annotated[JobPool, Depends(get_job_pool)],
) -> ImportAccepted:
    filename = file.filename or "upload.csv"
    staging_dir = cfg.staging_dir
    staging_dir.mkdir(parents=True, exist_ok=True)
    # 用作业 id 之外的临时名，避免与最终数据集文件混淆
    staging_path = staging_dir / f"upload-{filename}"

    written = 0
    try:
        with staging_path.open("wb") as sink:
            while chunk := await file.read(_UPLOAD_CHUNK):
                written += len(chunk)
                if written > cfg.max_import_bytes:
                    raise ValidationFailedError(
                        "文件超过单次导入上限",
                        field="file",
                        detail={"limit_bytes": cfg.max_import_bytes},
                        hint=f"当前上限为 {cfg.max_import_bytes // 1024**3} GB。",
                    )
                sink.write(chunk)
    except Exception:
        staging_path.unlink(missing_ok=True)
        raise
    finally:
        await file.close()

    if written == 0:
        staging_path.unlink(missing_ok=True)
        raise ValidationFailedError("文件为空", field="file", hint="请选择一个非空文件。")

    def task(ctx: JobContext) -> dict[str, Any]:
        try:
            return service.import_upload(
                staging_path=staging_path,
                filename=filename,
                size_bytes=written,
                ctx=ctx,
            )
        finally:
            staging_path.unlink(missing_ok=True)

    job = pool.submit("import", task)
    return ImportAccepted(job_id=job.id)


@router.get("/datasets", response_model=list[DatasetSummary], summary="数据集列表")
async def list_datasets(
    service: Annotated[DatasetService, Depends(get_dataset_service)],
) -> list[DatasetSummary]:
    return service.list_datasets()


@router.get("/datasets/{dataset_id}", response_model=DatasetSummary, summary="数据集详情")
async def get_dataset(
    dataset_id: str,
    service: Annotated[DatasetService, Depends(get_dataset_service)],
) -> DatasetSummary:
    return service.get_dataset(dataset_id)


@router.get(
    "/datasets/{dataset_id}/columns",
    response_model=list[ColumnInfo],
    summary="列定义",
)
async def get_columns(
    dataset_id: str,
    service: Annotated[DatasetService, Depends(get_dataset_service)],
) -> list[ColumnInfo]:
    return service.describe(dataset_id)


@router.get("/datasets/{dataset_id}/rows", response_model=RowsPage, summary="行分页（键集翻页）")
async def get_rows(
    dataset_id: str,
    service: Annotated[DatasetService, Depends(get_dataset_service)],
    limit: Annotated[int, Query(ge=1, le=5000)] = 200,
    after_rid: Annotated[int | None, Query(ge=0, description="上一页最后一行的 __rid")] = None,
) -> RowsPage:
    return service.read_rows(dataset_id, limit=limit, after_rid=after_rid)


@router.get("/datasets/{dataset_id}/stats", response_model=DatasetStats, summary="描述性统计")
async def get_stats(
    dataset_id: str,
    service: Annotated[DatasetService, Depends(get_dataset_service)],
) -> DatasetStats:
    return service.stats(dataset_id)


@router.delete(
    "/datasets/{dataset_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除数据集",
)
async def delete_dataset(
    dataset_id: str,
    service: Annotated[DatasetService, Depends(get_dataset_service)],
) -> None:
    service.delete(dataset_id)


@router.post(
    "/datasets/{dataset_id}/edits",
    response_model=DatasetEditResult,
    summary="应用清洗编辑（乐观并发）",
)
async def apply_edits(
    dataset_id: str,
    payload: DatasetEditRequest,
    service: Annotated[DatasetService, Depends(get_dataset_service)],
) -> DatasetEditResult:
    """原子地应用一批清洗操作并产生新版本。

    ``base_version`` 与当前版本不一致时返回 **409**——两次编辑不会被悄悄叠加。
    """
    operations = [operation.model_dump(mode="json") for operation in payload.operations]
    outcome = service.apply_edits(
        dataset_id,
        base_version=payload.base_version,
        operations=operations,
        message=payload.message,
    )
    return DatasetEditResult(**outcome)


@router.get(
    "/datasets/{dataset_id}/versions",
    response_model=list[ColumnVersionOut],
    summary="版本链",
)
async def list_versions(
    dataset_id: str,
    service: Annotated[DatasetService, Depends(get_dataset_service)],
) -> list[ColumnVersionOut]:
    return [ColumnVersionOut(**item) for item in service.list_versions(dataset_id)]
