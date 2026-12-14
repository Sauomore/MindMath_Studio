"""预设方程目录。

这一组断言是「旧版预设自身就解错」类缺陷（B-01/B-03/B-04/B-05）在数据层的护栏：
虽然真正的求解回归在 P2/P3，但目录必须先把语义写对。
"""

from __future__ import annotations

import pytest

from mindmath.kernel.errors import UnsupportedEquationError
from mindmath.kernel.expr.catalog import load_catalog


@pytest.fixture(scope="module")
def catalog():
    return load_catalog()


def test_catalog_size_matches_migrated_source(catalog) -> None:
    """旧 README 声称「50+ 预设」，实测为 31 条（文档漂移 E-06）。"""
    assert len(catalog) == 31


def test_category_distribution(catalog) -> None:
    counts = catalog.categories()
    assert counts == {"algebraic": 21, "ode": 5, "ode_system": 1, "pde": 4}


def test_ids_are_unique(catalog) -> None:
    ids = [e.id for e in catalog.entries]
    assert len(ids) == len(set(ids))


def test_every_entry_is_complete(catalog) -> None:
    for entry in catalog.entries:
        assert entry.expression.strip(), entry.id
        assert entry.name_zh and entry.name_en, entry.id
        assert entry.description_zh, entry.id
        assert entry.independent, f"{entry.id} 缺少自变量"
        assert entry.dependent, f"{entry.id} 缺少因变量"
        assert entry.category == entry.expected_kind or entry.category == "ode_system"


def test_params_never_collide_with_independent_variables(catalog) -> None:
    for entry in catalog.entries:
        assert not set(entry.params) & set(entry.independent), entry.id


def test_growth_ode_is_not_decay(catalog) -> None:
    """B-01：一阶增长方程必须描述为 +k·y，而不是被当成衰减。"""
    growth = catalog.by_id("ode_growth")
    assert growth.category == "ode"
    assert "dy/dt = k * y" in growth.expression.replace("  ", " ")
    assert "-k" not in growth.expression


def test_harmonic_oscillator_declares_no_damping_params(catalog) -> None:
    """B-03：简谐振动不应携带 zeta，否则会被静默注入 0.5 阻尼。"""
    harmonic = catalog.by_id("ode_harmonic")
    assert harmonic.params == ("omega",)
    assert "zeta" not in harmonic.expression


def test_lorenz_is_a_system(catalog) -> None:
    """B-04：洛伦兹必须是三元系统，而不是一阶标量 ODE。"""
    lorenz = catalog.by_id("lorenz")
    assert lorenz.category == "ode_system"
    assert lorenz.dependent == ("x", "y", "z")
    assert lorenz.expression.count("=") == 3


def test_convection_diffusion_keeps_convection_term(catalog) -> None:
    """B-05：对流项必须显式留在表达式里。"""
    conv = catalog.by_id("pde_convection_diffusion")
    assert "du/dx" in conv.expression
    assert conv.params == ("D", "v")


def test_by_id_raises_for_unknown(catalog) -> None:
    with pytest.raises(UnsupportedEquationError):
        catalog.by_id("does-not-exist")


def test_invalid_category_rejected(tmp_path) -> None:
    bad = tmp_path / "catalog.json"
    bad.write_text(
        '{"schema_version": 1, "entries": [{"id": "x", "expression": "y=x",'
        ' "category": "magic", "params": [], "independent": ["x"], "dependent": ["y"]}]}',
        encoding="utf-8",
    )
    with pytest.raises(UnsupportedEquationError) as exc:
        load_catalog(bad)
    assert "类别不合法" in str(exc.value.message)


def test_duplicate_ids_rejected(tmp_path) -> None:
    entry = (
        '{"id": "dup", "expression": "y=x", "category": "algebraic",'
        ' "params": [], "independent": ["x"], "dependent": ["y"]}'
    )
    bad = tmp_path / "catalog.json"
    bad.write_text(f'{{"entries": [{entry}, {entry}]}}', encoding="utf-8")
    with pytest.raises(UnsupportedEquationError) as exc:
        load_catalog(bad)
    assert "重复" in str(exc.value.message)


def test_missing_file_rejected(tmp_path) -> None:
    with pytest.raises(UnsupportedEquationError):
        load_catalog(tmp_path / "nope.json")
