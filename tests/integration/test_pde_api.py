"""PDE 求解端点的集成测试（P3）。"""

from __future__ import annotations

import math

import numpy as np
import pytest
from fastapi.testclient import TestClient


def _solve(client: TestClient, auth: dict[str, str], **payload: object):
    return client.post("/api/v2/kernel/pde", json=payload, headers=auth)


def test_heat_equation_matches_analytic(client: TestClient, auth: dict[str, str]) -> None:
    alpha = 0.1
    end_time = 0.1
    response = _solve(
        client,
        auth,
        expression="du/dt = alpha * d2u/dx2",
        x_span=[0, 1],
        t_span=[0, end_time],
        initial="u = sin(pi * x)",
        nx=51,
        params={"alpha": alpha},
        boundary=[0, 0],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    x = np.array(body["x"])
    exact = math.exp(-alpha * math.pi**2 * end_time) * np.sin(math.pi * x)
    assert np.abs(np.array(body["u"][-1]) - exact).max() < 1e-3
    assert body["method"] == "FTCS"
    assert body["cfl"]["lambda"] <= 0.5


def test_b05_advection_shifts_profile(client: TestClient, auth: dict[str, str]) -> None:
    response = _solve(
        client,
        auth,
        expression="du/dt = D * d2u/dx2 - v * du/dx",
        x_span=[0, 2],
        t_span=[0, 0.3],
        initial="u = exp(-((x - 0.5)**2) / (2 * 0.05**2))",
        nx=401,
        params={"D": 0.001, "v": 1.0},
        boundary=[0, 0],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    x = np.array(body["x"])
    profile = np.array(body["u"][-1])
    centroid = float(np.sum(x * profile) / np.sum(profile))
    assert centroid == pytest.approx(0.8, abs=2e-2)


def test_cfl_violation_is_rejected(client: TestClient, auth: dict[str, str]) -> None:
    response = _solve(
        client,
        auth,
        expression="du/dt = alpha * d2u/dx2",
        x_span=[0, 1],
        t_span=[0, 1],
        initial="u = sin(pi * x)",
        nx=51,
        dt=1.0,
        params={"alpha": 1.0},
    )
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "DOMAIN_ERROR"
    assert body["detail"]["suggested_dt"] is not None


def test_ode_is_rejected(client: TestClient, auth: dict[str, str]) -> None:
    response = _solve(
        client,
        auth,
        expression="dy/dt = -k * y",
        x_span=[0, 1],
        t_span=[0, 1],
        initial="u = 0",
        params={"k": 1.0},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "UNSUPPORTED_EQUATION"


def test_injection_is_rejected(client: TestClient, auth: dict[str, str]) -> None:
    response = _solve(
        client,
        auth,
        expression="du/dt = __import__('os').system('x')",
        x_span=[0, 1],
        t_span=[0, 1],
        initial="u = 0",
    )
    assert response.status_code == 422
    assert response.json()["code"] in {"ILLEGAL_CONSTRUCT", "ILLEGAL_FUNCTION"}


def test_snapshots_are_bounded(client: TestClient, auth: dict[str, str]) -> None:
    response = _solve(
        client,
        auth,
        expression="du/dt = alpha * d2u/dx2",
        x_span=[0, 1],
        t_span=[0, 0.1],
        initial="u = sin(pi * x)",
        nx=31,
        params={"alpha": 0.1},
        snapshots=5,
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body["u"]) <= 6
    assert len(body["t"]) == len(body["u"])


def test_grid_bounds_validated_by_schema(client: TestClient, auth: dict[str, str]) -> None:
    response = _solve(
        client,
        auth,
        expression="du/dt = alpha * d2u/dx2",
        x_span=[0, 1],
        t_span=[0, 1],
        initial="u = 0",
        nx=2,
        params={"alpha": 1.0},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_REQUEST"


def test_requires_token(client: TestClient) -> None:
    response = client.post(
        "/api/v2/kernel/pde",
        json={
            "expression": "du/dt = alpha*d2u/dx2",
            "x_span": [0, 1],
            "t_span": [0, 1],
            "initial": "u = 0",
        },
    )
    assert response.status_code == 401
