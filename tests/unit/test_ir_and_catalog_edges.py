"""IR 与目录的边界分支（未被黄金回归覆盖的部分）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mindmath.kernel.errors import UnsupportedEquationError
from mindmath.kernel.expr.catalog import load_catalog
from mindmath.kernel.expr.ir import build_ir, classify
from mindmath.kernel.expr.parser import parse_equation


def test_classify_shortcut() -> None:
    parsed = parse_equation("dy/dt = k*y", dependent=("y",), independent=("t",), parameters=("k",))
    assert classify(parsed, raw="dy/dt = k*y") == "ode"


def test_algebraic_without_dependent_rejected() -> None:
    """既没导数、又没声明因变量 → 无法判断在解什么，必须报错。"""
    parsed = parse_equation("2 + 3", independent=("x",))
    with pytest.raises(UnsupportedEquationError) as exc:
        build_ir(parsed, raw="2 + 3")
    assert "因变量" in exc.value.message


def test_third_order_derivative_order_counted() -> None:
    parsed = parse_equation("d3y/dt3 = -y", dependent=("y",), independent=("t",))
    ir = build_ir(parsed, raw="d3y/dt3 = -y")
    assert ir.order == 3
    assert ir.kind == "ode"


def test_nodes_is_positive() -> None:
    parsed = parse_equation(
        "y = a*x + b", dependent=("y",), independent=("x",), parameters=("a", "b")
    )
    ir = build_ir(parsed, raw="y = a*x + b")
    assert ir.nodes > 0


def test_is_scalar_ode_property() -> None:
    parsed = parse_equation("dy/dt = k*y", dependent=("y",), independent=("t",), parameters=("k",))
    assert build_ir(parsed, raw="dy/dt = k*y").is_scalar_ode is True


# ── 目录校验 ────────────────────────────────────────────────────
def _write(tmp_path: Path, payload: object) -> Path:
    target = tmp_path / "catalog.json"
    target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return target


def _entry(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "id": "x",
        "expression": "y = x",
        "category": "algebraic",
        "params": [],
        "independent": ["x"],
        "dependent": ["y"],
    }
    base.update(overrides)
    return base


def test_catalog_by_category_and_lookup() -> None:
    catalog = load_catalog()
    assert len(catalog.by_category("ode")) == 5
    assert catalog.by_category("nonexistent") == ()
    entry = catalog.by_id("ode_decay")
    assert entry.name_en


def test_catalog_missing_id(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedEquationError) as exc:
        load_catalog(
            _write(tmp_path, {"entries": [{"expression": "y=x", "category": "algebraic"}]})
        )
    assert "id" in exc.value.message


def test_catalog_missing_expression(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedEquationError):
        load_catalog(_write(tmp_path, {"entries": [_entry(expression="   ")]}))


def test_catalog_bad_list_field(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedEquationError):
        load_catalog(_write(tmp_path, {"entries": [_entry(params="not-a-list")]}))


def test_catalog_param_independent_clash(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedEquationError) as exc:
        load_catalog(_write(tmp_path, {"entries": [_entry(params=["x"])]}))
    assert "重名" in exc.value.message


def test_catalog_invalid_json(tmp_path: Path) -> None:
    target = tmp_path / "catalog.json"
    target.write_text("{not json", encoding="utf-8")
    with pytest.raises(UnsupportedEquationError):
        load_catalog(target)


def test_catalog_root_not_object(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedEquationError):
        load_catalog(_write(tmp_path, [1, 2, 3]))


def test_catalog_missing_entries(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedEquationError):
        load_catalog(_write(tmp_path, {"schema_version": 1}))


def test_catalog_bad_derived(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedEquationError):
        load_catalog(_write(tmp_path, {"entries": [_entry(derived=["d1", "x"])]}))


def test_catalog_derived_dict_roundtrip() -> None:
    entry = load_catalog().by_id("black_scholes")
    assert entry.derived_dict["d1"].startswith("(log(S / K)")
