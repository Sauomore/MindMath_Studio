"""预设目录端点（P6）：前端靠它列出全部预设并渲染公式。"""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_presets_list_is_complete(client: TestClient, auth: dict[str, str]) -> None:
    response = client.get("/api/v2/presets", headers=auth)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body) == 31
    categories = {item["category"] for item in body}
    assert categories == {"algebraic", "ode", "ode_system", "pde"}


def test_presets_carry_latex(client: TestClient, auth: dict[str, str]) -> None:
    """每一条都必须有 LaTeX，否则前端只能显示原始表达式。"""
    body = client.get("/api/v2/presets", headers=auth).json()
    missing = [item["id"] for item in body if not item["latex"]]
    assert not missing, f"这些预设缺少 LaTeX：{missing}"
    growth = next(item for item in body if item["id"] == "ode_growth")
    assert "frac" in growth["latex"] or "d" in growth["latex"]


def test_presets_descriptions_use_markdown_math(client: TestClient, auth: dict[str, str]) -> None:
    """描述里应当带 $...$ 行内公式，前端才能渲染出来。"""
    body = client.get("/api/v2/presets", headers=auth).json()
    growth = next(item for item in body if item["id"] == "ode_growth")
    assert "$" in growth["description_zh"]
    assert "$" in growth["description_en"]


def test_presets_require_token(client: TestClient) -> None:
    assert client.get("/api/v2/presets").status_code == 401
