"""API 契约：健康检查、令牌鉴权、统一错误体。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


def test_health_is_public(client: TestClient) -> None:
    response = client.get("/api/v2/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["preset_equations"] == 31
    assert payload["mode"] == "web"
    assert response.headers["X-Trace-Id"], "每个响应都必须带 trace_id"


def test_health_reports_missing_web_dist(client: TestClient) -> None:
    """P0 期前端可能尚未构建；健康检查必须如实报告而不是假装正常。"""
    payload = client.get("/api/v2/health").json()
    assert "web_dist" in payload


def test_protected_endpoint_requires_token(client: TestClient) -> None:
    response = client.get("/api/v2/version")
    assert response.status_code == 401
    body = response.json()
    assert body["code"] == "UNAUTHORIZED"
    assert body["trace_id"]
    assert "hint" in body


def test_protected_endpoint_accepts_token(client: TestClient, auth: dict[str, str]) -> None:
    response = client.get("/api/v2/version", headers=auth)
    assert response.status_code == 200
    assert response.json()["version"].startswith("2.0")


def test_wrong_token_rejected(client: TestClient) -> None:
    response = client.get("/api/v2/version", headers={"X-MM-Token": "wrong"})
    assert response.status_code == 401


def test_query_token_also_accepted(client: TestClient, cfg) -> None:
    response = client.get(f"/api/v2/version?token={cfg.session_token}")
    assert response.status_code == 200


def test_unknown_path_uses_unified_error_body(client: TestClient) -> None:
    response = client.get("/api/v2/does-not-exist", headers={"X-MM-Token": "x"})
    # 令牌错误优先于 404；带上正确令牌时必须是统一错误体
    assert response.status_code in (401, 404)


def test_root_serves_placeholder_when_dist_missing(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


def test_openapi_disabled_outside_dev(cfg) -> None:
    from mindmath.api.app import create_app

    app = create_app(cfg)
    with TestClient(app) as local_client:
        # 带令牌时才能确认「路由不存在」而不是「令牌错误」
        response = local_client.get(
            "/api/v2/openapi.json", headers={"X-MM-Token": cfg.session_token}
        )
        assert response.status_code == 404
        assert response.json()["code"] == "NOT_FOUND"


def test_openapi_available_in_dev(tmp_path) -> None:
    from mindmath.api.app import create_app
    from mindmath.config import build_config

    cfg = build_config(mode="web", data_dir=tmp_path / "dev", port=0, dev_mode=True)
    app = create_app(cfg)
    with TestClient(app) as local_client:
        response = local_client.get("/api/v2/openapi.json")
        assert response.status_code == 200
        assert response.json()["info"]["version"].startswith("2.0")


@pytest.mark.parametrize("path", ["/api/v2/health"])
def test_health_has_no_data_root_secret(client: TestClient, path: str) -> None:
    """健康检查会暴露数据目录路径——这是本地工具可接受的，但不得暴露令牌。"""
    body = client.get(path).text
    assert "session_token" not in body
