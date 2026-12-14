"""ODE 求解端点的集成测试（P3）。"""

from __future__ import annotations

import math
from itertools import pairwise

import pytest
from fastapi.testclient import TestClient


def _solve(client: TestClient, auth: dict[str, str], **payload: object):
    return client.post("/api/v2/kernel/ode", json=payload, headers=auth)


def test_growth_matches_exponential(client: TestClient, auth: dict[str, str]) -> None:
    """B-01 的端到端回归：增长必须解成 e^t。"""
    response = _solve(
        client,
        auth,
        expression="dy/dt = k * y",
        t_span=[0, 1],
        y0=[1.0],
        params={"k": 1.0},
        points=51,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["labels"] == ["y"]
    assert body["order"] == 1
    values = body["series"]["y"]
    assert values[-1] == pytest.approx(math.e, rel=1e-5)
    assert all(b > a for a, b in pairwise(values))


def test_harmonic_keeps_amplitude(client: TestClient, auth: dict[str, str]) -> None:
    """B-03 的端到端回归：一个周期后振幅必须回到 1。"""
    omega = 2.0
    response = _solve(
        client,
        auth,
        expression="d2y/dt2 + omega**2 * y = 0",
        t_span=[0, 2 * math.pi / omega],
        y0=[1.0, 0.0],
        params={"omega": omega},
        points=201,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["labels"] == ["y", "y'"]
    series = body["series"]["y"]
    assert series[0] == pytest.approx(1.0, abs=1e-9)
    assert series[-1] == pytest.approx(1.0, abs=1e-4)


def test_stiff_problem_reports_method(client: TestClient, auth: dict[str, str]) -> None:
    response = _solve(
        client,
        auth,
        expression="dy/dt = -k * y",
        t_span=[0, 1],
        y0=[1.0],
        params={"k": 1.0e4},
        points=21,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["stiff"] is True
    assert body["method"] == "Radau"
    assert any("刚性" in warning for warning in body["warnings"])


def test_lorenz_system(client: TestClient, auth: dict[str, str]) -> None:
    response = _solve(
        client,
        auth,
        expression="dx/dt = sigma*(y-x); dy/dt = x*(rho-z)-y; dz/dt = x*y-beta*z",
        t_span=[0, 5],
        y0=[1.0, 1.0, 1.0],
        params={"sigma": 10.0, "rho": 28.0, "beta": 8 / 3},
        points=101,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body["series"]) == {"x", "y", "z"}
    assert len(body["t"]) == 101


def test_initial_condition_mismatch_is_rejected(client: TestClient, auth: dict[str, str]) -> None:
    response = _solve(
        client, auth, expression="d2y/dt2 + y = 0", t_span=[0, 1], y0=[1.0], points=11
    )
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "DOMAIN_ERROR"
    assert body["detail"]["expected"] == 2


def test_reversed_span_is_rejected(client: TestClient, auth: dict[str, str]) -> None:
    response = _solve(client, auth, expression="dy/dt = -y", t_span=[1, 0], y0=[1.0], points=11)
    assert response.status_code == 422
    assert response.json()["code"] == "DOMAIN_ERROR"


def test_injection_is_rejected(client: TestClient, auth: dict[str, str]) -> None:
    response = _solve(
        client,
        auth,
        expression="dy/dt = __import__('os').system('echo pwned')",
        t_span=[0, 1],
        y0=[1.0],
        points=11,
    )
    assert response.status_code == 422
    assert response.json()["code"] in {"ILLEGAL_CONSTRUCT", "ILLEGAL_FUNCTION"}


def test_points_out_of_range_is_schema_error(client: TestClient, auth: dict[str, str]) -> None:
    response = _solve(client, auth, expression="dy/dt = -y", t_span=[0, 1], y0=[1.0], points=1)
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_REQUEST"


def test_requires_token(client: TestClient) -> None:
    response = client.post(
        "/api/v2/kernel/ode", json={"expression": "dy/dt=-y", "t_span": [0, 1], "y0": [1.0]}
    )
    assert response.status_code == 401


def test_events_are_reported(client: TestClient, auth: dict[str, str]) -> None:
    """事件穿越时刻必须是求解器精度，而不是网格分辨率。"""
    response = _solve(
        client,
        auth,
        expression="dy/dt = k * y",
        t_span=[0, 1],
        y0=[1.0],
        params={"k": 1.0},
        points=3,
        events=[{"expression": "y - 2", "direction": 1}],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["events"]) == 1
    assert body["events"][0]["time"] == pytest.approx(0.693147, abs=1e-6)
    assert body["events"][0]["label"] == "y - 2"


def test_invalid_event_direction_is_schema_error(client: TestClient, auth: dict[str, str]) -> None:
    response = _solve(
        client,
        auth,
        expression="dy/dt = -y",
        t_span=[0, 1],
        y0=[1.0],
        events=[{"expression": "y", "direction": 3}],
    )
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_REQUEST"
