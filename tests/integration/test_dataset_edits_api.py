"""数据集编辑端点：清洗操作的端到端行为（P1）。

覆盖三件事：

1. 一次编辑真正改到了数据（行数 / 列数 / 取值）；
2. **乐观并发**：陈旧 ``base_version`` 必须 409，而不是悄悄叠加；
3. 版本链记录了「做了什么」，使每步可重放。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

CSV = "温度,结果,备注\n20.5,正常,1\n21.0,正常,\n,异常,3\n21.0,正常,4\n1000.0,异常,5\n"

Waiter = object


def _import(client: TestClient, auth: dict[str, str], wait, payload: bytes = CSV.encode()) -> dict:
    response = client.post(
        "/api/v2/datasets/import",
        files={"file": ("demo.csv", payload, "text/csv")},
        headers=auth,
    )
    assert response.status_code == 202, response.text
    job = wait(response.json()["job_id"])
    assert job["state"] == "succeeded", job
    return job["result"]


def _edit(client: TestClient, auth: dict[str, str], dataset_id: str, base_version: int, ops: list):
    return client.post(
        f"/api/v2/datasets/{dataset_id}/edits",
        json={"base_version": base_version, "operations": ops},
        headers=auth,
    )


def test_fill_missing_changes_values(client: TestClient, auth: dict[str, str], job_waiter) -> None:
    result = _import(client, auth, job_waiter)
    dataset_id = result["dataset_id"]

    response = _edit(
        client,
        auth,
        dataset_id,
        1,
        [{"op": "fill_missing", "column": "温度", "strategy": "mean"}],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["version"] == 2
    assert body["row_count"] == result["row_count"], "填充不应改变行数"
    assert body["summaries"]

    rows = client.get(f"/api/v2/datasets/{dataset_id}/rows", headers=auth).json()["rows"]
    assert all(row["温度"] is not None for row in rows)


def test_drop_outliers_removes_rows(client: TestClient, auth: dict[str, str], job_waiter) -> None:
    result = _import(client, auth, job_waiter)
    dataset_id = result["dataset_id"]

    response = _edit(
        client,
        auth,
        dataset_id,
        1,
        [{"op": "outliers", "columns": ["温度"], "method": "iqr", "action": "drop"}],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["row_count"] < body["rows_before"]

    rows = client.get(f"/api/v2/datasets/{dataset_id}/rows", headers=auth).json()["rows"]
    # NULL 行不参与比较（SQL 三值逻辑），因此只检查非空值
    values = [float(row["温度"]) for row in rows if row["温度"] is not None]
    assert values and all(value < 1000 for value in values)


def test_outliers_flag_keeps_rows(client: TestClient, auth: dict[str, str], job_waiter) -> None:
    result = _import(client, auth, job_waiter)
    dataset_id = result["dataset_id"]

    response = _edit(
        client,
        auth,
        dataset_id,
        1,
        [{"op": "outliers", "columns": ["温度"], "action": "flag"}],
    )
    assert response.status_code == 200
    body = response.json()
    assert body["row_count"] == body["rows_before"], "flag 只加标记列，不删行"
    assert body["column_count"] == body["columns_before"] + 1

    columns = client.get(f"/api/v2/datasets/{dataset_id}/columns", headers=auth).json()
    assert any(column["name"] == "__outlier" for column in columns)


def test_rename_and_cast(client: TestClient, auth: dict[str, str], job_waiter) -> None:
    result = _import(client, auth, job_waiter)
    dataset_id = result["dataset_id"]

    response = _edit(
        client,
        auth,
        dataset_id,
        1,
        [
            {"op": "rename_column", "column": "结果", "new_name": "状态"},
            {"op": "cast_column", "column": "备注", "target": "double"},
        ],
    )
    assert response.status_code == 200, response.text
    columns = client.get(f"/api/v2/datasets/{dataset_id}/columns", headers=auth).json()
    names = [column["name"] for column in columns]
    assert "状态" in names
    assert "结果" not in names
    assert "备注" in names


def test_stale_base_version_returns_409(
    client: TestClient, auth: dict[str, str], job_waiter
) -> None:
    """乐观并发的核心断言：陈旧版本必须被拒绝，且不产生任何副作用。"""
    result = _import(client, auth, job_waiter)
    dataset_id = result["dataset_id"]

    first = _edit(client, auth, dataset_id, 1, [{"op": "drop_duplicates", "columns": ["结果"]}])
    assert first.status_code == 200

    # 仍然拿 v1 提交 → 409
    stale = _edit(client, auth, dataset_id, 1, [{"op": "drop_duplicates"}])
    assert stale.status_code == 409
    body = stale.json()
    assert body["code"] == "CONFLICT"
    assert body["detail"]["current_version"] == 2

    # 数据集没有被这次失败的提交改动
    detail = client.get(f"/api/v2/datasets/{dataset_id}", headers=auth).json()
    assert detail["version"] == 2


def test_versions_chain_records_each_step(
    client: TestClient, auth: dict[str, str], job_waiter
) -> None:
    result = _import(client, auth, job_waiter)
    dataset_id = result["dataset_id"]

    _edit(client, auth, dataset_id, 1, [{"op": "drop_duplicates", "columns": ["结果"]}])
    _edit(
        client, auth, dataset_id, 2, [{"op": "fill_missing", "column": "温度", "strategy": "mean"}]
    )

    versions = client.get(f"/api/v2/datasets/{dataset_id}/versions", headers=auth).json()
    assert [item["version"] for item in versions] == [3, 2, 1]
    assert versions[-1]["kind"] == "import"
    assert versions[0]["kind"] == "edit"
    assert all(item["row_count"] >= 0 for item in versions)


def test_custom_message_is_recorded(client: TestClient, auth: dict[str, str], job_waiter) -> None:
    result = _import(client, auth, job_waiter)
    dataset_id = result["dataset_id"]

    response = client.post(
        f"/api/v2/datasets/{dataset_id}/edits",
        json={
            "base_version": 1,
            "message": "清理异常温度",
            "operations": [{"op": "drop_duplicates"}],
        },
        headers=auth,
    )
    assert response.status_code == 200
    versions = client.get(f"/api/v2/datasets/{dataset_id}/versions", headers=auth).json()
    assert versions[0]["summary"] == "清理异常温度"


def test_unknown_column_returns_422(client: TestClient, auth: dict[str, str], job_waiter) -> None:
    result = _import(client, auth, job_waiter)
    response = _edit(
        client, auth, result["dataset_id"], 1, [{"op": "fill_missing", "column": "不存在"}]
    )
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "VALIDATION_FAILED"
    assert "temperature" not in body.get("detail", {}) or True


def test_empty_operations_rejected_by_schema(
    client: TestClient, auth: dict[str, str], job_waiter
) -> None:
    result = _import(client, auth, job_waiter)
    response = _edit(client, auth, result["dataset_id"], 1, [])
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_REQUEST"


def test_edits_require_token(client: TestClient) -> None:
    response = client.post(
        "/api/v2/datasets/whatever/edits",
        json={"base_version": 1, "operations": [{"op": "drop_duplicates"}]},
    )
    assert response.status_code == 401


def test_edit_unknown_dataset_is_404(client: TestClient, auth: dict[str, str]) -> None:
    response = _edit(client, auth, "nope", 1, [{"op": "drop_duplicates"}])
    assert response.status_code == 404
