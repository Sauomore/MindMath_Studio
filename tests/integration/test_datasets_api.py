"""数据集端到端集成：上传 → 作业 → 行分页 → 统计 → 删除。"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

CSV_UTF8 = "温度,压力,结果\n20.5,1.01,正常\n21.0,1.02,异常\n22.5,1.03,正常\n"

Waiter = Callable[..., dict[str, Any]]


def _post_import(client: TestClient, auth: dict[str, str], name: str, payload: bytes):
    return client.post(
        "/api/v2/datasets/import",
        files={"file": (name, payload, "text/csv")},
        headers=auth,
    )


def _import_and_wait(
    client: TestClient,
    auth: dict[str, str],
    wait: Waiter,
    name: str,
    payload: bytes,
) -> dict[str, Any]:
    response = _post_import(client, auth, name, payload)
    assert response.status_code == 202, response.text
    job = wait(response.json()["job_id"])
    assert job["state"] == "succeeded", job
    result: dict[str, Any] = job["result"]
    return result


def test_import_returns_accepted_job(
    client: TestClient, auth: dict[str, str], job_waiter: Waiter
) -> None:
    response = _post_import(client, auth, "sample.csv", CSV_UTF8.encode())
    assert response.status_code == 202
    body = response.json()
    assert body["job_id"]
    assert body["kind"] == "import"
    job_waiter(body["job_id"])


def test_full_lifecycle(client: TestClient, auth: dict[str, str], job_waiter: Waiter) -> None:
    result = _import_and_wait(client, auth, job_waiter, "sample.csv", CSV_UTF8.encode())
    dataset_id = result["dataset_id"]
    assert result["row_count"] == 3
    assert result["column_count"] == 3
    assert result["encoding"] == "utf-8"

    # ── 列表 ────────────────────────────────────────────────
    listing = client.get("/api/v2/datasets", headers=auth).json()
    assert len(listing) == 1
    assert listing[0]["id"] == dataset_id
    assert listing[0]["name"] == "sample"
    assert listing[0]["row_count"] == 3

    # ── 详情与列定义 ────────────────────────────────────────
    detail = client.get(f"/api/v2/datasets/{dataset_id}", headers=auth).json()
    assert detail["column_count"] == 3
    columns = client.get(f"/api/v2/datasets/{dataset_id}/columns", headers=auth).json()
    assert [column["name"] for column in columns] == ["__rid", "温度", "压力", "结果"]
    assert columns[0]["hidden"] is True

    # ── 键集翻页 ────────────────────────────────────────────
    first = client.get(
        f"/api/v2/datasets/{dataset_id}/rows", params={"limit": 2}, headers=auth
    ).json()
    assert len(first["rows"]) == 2
    assert first["total_rows"] == 3
    assert first["next_after_rid"] is not None
    assert first["rows"][0]["温度"] == 20.5

    second = client.get(
        f"/api/v2/datasets/{dataset_id}/rows",
        params={"limit": 2, "after_rid": first["next_after_rid"]},
        headers=auth,
    ).json()
    assert len(second["rows"]) == 1
    assert second["next_after_rid"] is None
    assert second["rows"][0]["温度"] == 22.5

    # ── 统计 ────────────────────────────────────────────────
    stats = client.get(f"/api/v2/datasets/{dataset_id}/stats", headers=auth).json()
    by_name = {column["name"]: column for column in stats["columns"]}
    assert "__rid" not in by_name, "内部列不应出现在统计里"
    assert by_name["温度"]["average"] == pytest.approx(21.3333, abs=1e-3)
    assert by_name["温度"]["count"] == 3
    assert by_name["结果"]["average"] is None, "文本列没有均值"

    # ── 删除 ────────────────────────────────────────────────
    assert client.delete(f"/api/v2/datasets/{dataset_id}", headers=auth).status_code == 204
    assert client.get(f"/api/v2/datasets/{dataset_id}", headers=auth).status_code == 404
    assert client.get("/api/v2/datasets", headers=auth).json() == []


def test_gb18030_file_is_transcoded(
    client: TestClient, auth: dict[str, str], job_waiter: Waiter
) -> None:
    """中文 CSV 最常见的真实编码是 GB18030（Excel 另存）。"""
    payload = "温度,压力\n20.5,1.01\n21.0,1.02\n".encode("gb18030")
    result = _import_and_wait(client, auth, job_waiter, "gbk.csv", payload)
    assert result["encoding"] == "gb18030"
    assert any("GB18030" in warning for warning in result["warnings"])

    rows = client.get(f"/api/v2/datasets/{result['dataset_id']}/rows", headers=auth).json()["rows"]
    assert rows[0]["温度"] == 20.5, "中文列名与数值必须正确解析"


def test_tab_separated_file(client: TestClient, auth: dict[str, str], job_waiter: Waiter) -> None:
    payload = b"a\tb\n1\t2\n3\t4\n"
    result = _import_and_wait(client, auth, job_waiter, "tab.tsv", payload)
    assert result["delimiter"] == "\t"
    assert result["column_count"] == 2


def test_empty_file_rejected(client: TestClient, auth: dict[str, str]) -> None:
    response = _post_import(client, auth, "empty.csv", b"")
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_FAILED"


def test_unknown_dataset_is_404(client: TestClient, auth: dict[str, str]) -> None:
    response = client.get("/api/v2/datasets/nope", headers=auth)
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_rows_limit_is_validated(
    client: TestClient, auth: dict[str, str], job_waiter: Waiter
) -> None:
    result = _import_and_wait(client, auth, job_waiter, "sample.csv", CSV_UTF8.encode())
    response = client.get(
        f"/api/v2/datasets/{result['dataset_id']}/rows",
        params={"limit": 10_000},
        headers=auth,
    )
    assert response.status_code == 400, "超过上限应被 schema 拒绝"


def test_datasets_require_token(client: TestClient) -> None:
    assert client.get("/api/v2/datasets").status_code == 401


def test_unknown_job_is_404(client: TestClient, auth: dict[str, str]) -> None:
    response = client.get("/api/v2/jobs/nope", headers=auth)
    assert response.status_code == 404


def test_job_cancel_endpoint(client: TestClient, auth: dict[str, str], job_waiter: Waiter) -> None:
    response = _post_import(client, auth, "sample.csv", CSV_UTF8.encode())
    job_id = response.json()["job_id"]
    cancel = client.post(f"/api/v2/jobs/{job_id}/cancel", headers=auth)
    assert cancel.status_code == 200
    job_waiter(job_id)


def test_sse_stream_terminates(
    client: TestClient, auth: dict[str, str], job_waiter: Waiter
) -> None:
    """SSE 必须能结束，不能悬挂连接（§8.5）。"""
    response = _post_import(client, auth, "sample.csv", CSV_UTF8.encode())
    job_id = response.json()["job_id"]
    job_waiter(job_id)

    with client.stream(
        "GET", f"/api/v2/jobs/{job_id}/events", params={"token": auth["X-MM-Token"]}
    ) as stream:
        assert stream.status_code == 200
        chunks: list[str] = []
        started = time.monotonic()
        for chunk in stream.iter_text():
            chunks.append(chunk)
            if "event: done" in chunk or time.monotonic() - started > 5:
                break
    assert any("event: done" in chunk for chunk in chunks)
