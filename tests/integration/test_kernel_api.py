"""内核端点的集成测试：解析/分类与曲线求值。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


def test_inspect_classifies_ode(client: TestClient, auth: dict[str, str]) -> None:
    response = client.post(
        "/api/v2/kernel/inspect",
        json={
            "expression": "dy/dt = k * y",
            "dependent": ["y"],
            "independent": ["t"],
            "parameters": ["k"],
        },
        headers=auth,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "ode"
    assert body["order"] == 1
    assert body["linear"] is True
    assert body["dependent"] == ["y"]
    assert "frac" in body["latex"] or "d" in body["latex"]


def test_inspect_lorenz_is_system(client: TestClient, auth: dict[str, str]) -> None:
    response = client.post(
        "/api/v2/kernel/inspect",
        json={
            "expression": "dx/dt = sigma*(y-x); dy/dt = x*(rho-z)-y; dz/dt = x*y-beta*z",
            "parameters": ["sigma", "rho", "beta"],
        },
        headers=auth,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["kind"] == "ode_system"
    assert body["linear"] is False
    assert body["dependent"] == ["x", "y", "z"]


def test_inspect_black_scholes_with_derived(client: TestClient, auth: dict[str, str]) -> None:
    response = client.post(
        "/api/v2/kernel/inspect",
        json={
            "expression": "C = S * N(d1) - K * exp(-r * T) * N(d2)",
            "dependent": ["C"],
            "independent": ["S"],
            "parameters": ["K", "r", "T", "sigma"],
            "derived": {
                "d1": "(log(S / K) + (r + 0.5 * sigma**2) * T) / (sigma * sqrt(T))",
                "d2": "d1 - sigma * sqrt(T)",
            },
        },
        headers=auth,
    )
    assert response.status_code == 200, response.text
    assert response.json()["kind"] == "algebraic"


def test_inspect_rejects_code_injection(client: TestClient, auth: dict[str, str]) -> None:
    """S-01：注入尝试必须是 4xx 且带结构化 code，而不是 500。"""
    response = client.post(
        "/api/v2/kernel/inspect",
        json={"expression": "().__class__.__base__.__subclasses__()", "independent": ["x"]},
        headers=auth,
    )
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "ILLEGAL_CONSTRUCT"
    assert "trace_id" in body


def test_inspect_reports_syntax_error(client: TestClient, auth: dict[str, str]) -> None:
    response = client.post(
        "/api/v2/kernel/inspect",
        json={"expression": "x +* 2", "independent": ["x"]},
        headers=auth,
    )
    assert response.status_code == 422
    assert response.json()["code"] == "UNSUPPORTED_EQUATION"


def test_inspect_unknown_symbol(client: TestClient, auth: dict[str, str]) -> None:
    response = client.post(
        "/api/v2/kernel/inspect",
        json={"expression": "x + zzz", "independent": ["x"]},
        headers=auth,
    )
    assert response.status_code == 422
    assert response.json()["code"] == "UNKNOWN_SYMBOL"


def test_inspect_requires_token(client: TestClient) -> None:
    response = client.post("/api/v2/kernel/inspect", json={"expression": "y = x"})
    assert response.status_code == 401


def test_curve_returns_points(client: TestClient, auth: dict[str, str]) -> None:
    response = client.post(
        "/api/v2/kernel/curve",
        json={
            "expression": "y = a * exp(b * x)",
            "x_min": 0,
            "x_max": 2,
            "steps": 5,
            "params": {"a": 2.0, "b": 0.5},
        },
        headers=auth,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["x"]) == 5
    assert len(body["y"]) == 5
    assert body["y"][0] == pytest.approx(2.0)
    assert body["domain_issues"] == []


def test_curve_reports_domain_issues(client: TestClient, auth: dict[str, str]) -> None:
    response = client.post(
        "/api/v2/kernel/curve",
        json={"expression": "y = log(x)", "x_min": -1, "x_max": 1, "steps": 5},
        headers=auth,
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body["domain_issues"]) == 3
    assert {issue["reason"] for issue in body["domain_issues"]} == {"log_domain"}
    assert any("无定义" in warning for warning in body["warnings"])


def test_curve_rejects_bad_range(client: TestClient, auth: dict[str, str]) -> None:
    response = client.post(
        "/api/v2/kernel/curve",
        json={"expression": "y = x", "x_min": 1, "x_max": 0},
        headers=auth,
    )
    assert response.status_code == 422
    assert response.json()["code"] == "DOMAIN_ERROR"


def test_curve_steps_validated_by_schema(client: TestClient, auth: dict[str, str]) -> None:
    response = client.post(
        "/api/v2/kernel/curve",
        json={"expression": "y = x", "steps": 1},
        headers=auth,
    )
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_REQUEST"
