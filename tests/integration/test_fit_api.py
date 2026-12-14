from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


def _fit(client: TestClient, auth: dict[str, str], **payload: object):
    return client.post("/api/v2/kernel/fit", json=payload, headers=auth)


def test_fit_recovers_parameters(client: TestClient, auth: dict[str, str]) -> None:
    import numpy as np

    x = np.linspace(0.0, 4.0, 60)
    y = 2.5 * np.exp(-0.7 * x)
    response = _fit(client, auth, model="y = a * exp(-b * x)", x=x.tolist(), y=y.tolist())
    assert response.status_code == 200, response.text
    body = response.json()
    values = {item["name"]: item["value"] for item in body["params"]}
    assert values["a"] == pytest.approx(2.5, rel=1e-4)
    assert values["b"] == pytest.approx(0.7, rel=1e-4)
    assert body["r2"] == pytest.approx(1.0, abs=1e-9)


def test_fit_reports_undefined_r2_as_null(client: TestClient, auth: dict[str, str]) -> None:
    """B-02：所有 y 相同 → R² 必须为 null，不能变成 0。"""
    response = _fit(client, auth, model="y = c", x=[0.0, 0.5, 1.0, 1.5], y=[3.0] * 4)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["r2"] is None
    assert any("R² 无定义" in warning for warning in body["warnings"])


def test_fit_reports_undefined_aic_as_null(client: TestClient, auth: dict[str, str]) -> None:
    """B-06：完美拟合 → AIC 必须为 null。"""
    import numpy as np

    x = np.linspace(0.0, 2.0, 20)
    y = 2.0 * x + 1.0
    response = _fit(client, auth, model="y = m * x + c", x=x.tolist(), y=y.tolist())
    assert response.status_code == 200
    body = response.json()
    assert body["aic"] is None
    assert body["r2"] == pytest.approx(1.0)
    assert any("AIC/BIC 无定义" in warning for warning in body["warnings"])


def test_fit_rejects_too_few_points(client: TestClient, auth: dict[str, str]) -> None:
    response = _fit(client, auth, model="y = m * x", x=[1.0, 2.0], y=[1.0, 2.0])
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_REQUEST"


def test_fit_rejects_injection(client: TestClient, auth: dict[str, str]) -> None:
    response = _fit(
        client,
        auth,
        model="y = __import__('os').system('x') * a",
        x=[1.0, 2.0, 3.0],
        y=[1.0, 2.0, 3.0],
    )
    assert response.status_code == 422
    assert response.json()["code"] in {"ILLEGAL_CONSTRUCT", "ILLEGAL_FUNCTION"}


def test_fit_requires_token(client: TestClient) -> None:
    response = client.post(
        "/api/v2/kernel/fit", json={"model": "y = m*x", "x": [1.0, 2.0, 3.0], "y": [1.0, 2.0, 3.0]}
    )
    assert response.status_code == 401
