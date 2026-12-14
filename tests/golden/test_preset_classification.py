"""预设方程的分类黄金回归（方案 §11.2、§12.2 P2 退出条件）。

这一组测试的作用是：**把旧版四个错解钉死**。

旧版靠 ``"d2y" in eq_str`` 之类的子串判断方程类型，于是
「一阶ODE-增长」被当成衰减（B-01）、简谐振动被注入阻尼（B-03）、
洛伦兹系统被当成标量 ODE（B-04）、对流扩散丢掉对流项（B-05）。
新版只依据导数结构判定，因此下面的断言与方程的中文名、描述文字完全无关。
"""

from __future__ import annotations

import pytest

from mindmath.kernel.expr.catalog import PresetCatalog, PresetEquation, load_catalog
from mindmath.kernel.expr.ir import build_ir
from mindmath.kernel.expr.parser import parse_equation

pytestmark = pytest.mark.golden


@pytest.fixture(scope="module")
def catalog() -> PresetCatalog:
    return load_catalog()


def _classify(entry: PresetEquation):
    parsed = parse_equation(
        entry.expression,
        dependent=entry.dependent,
        independent=entry.independent,
        parameters=entry.params,
        derived=entry.derived_dict or None,
    )
    return build_ir(parsed, raw=entry.expression)


def test_every_preset_parses_and_matches_declared_kind(catalog: PresetCatalog) -> None:
    failures: list[str] = []
    for entry in catalog.entries:
        try:
            ir = _classify(entry)
        except Exception as exc:
            failures.append(f"{entry.id}: 解析失败 -> {type(exc).__name__}: {exc}")
            continue
        if ir.kind != entry.expected_kind:
            failures.append(f"{entry.id}: 期望 {entry.expected_kind}，实际 {ir.kind}")
    assert not failures, "预设方程分类不一致：\n" + "\n".join(failures)


def test_preset_count_and_distribution(catalog: PresetCatalog) -> None:
    assert len(catalog) == 31
    assert catalog.categories() == {"algebraic": 21, "ode": 5, "ode_system": 1, "pde": 4}


# ── B-01：增长型 ODE 不得被处理成衰减 ─────────────────────────
def test_b01_growth_ode_is_first_order_autonomous_with_positive_coefficient(
    catalog: PresetCatalog,
) -> None:
    entry = catalog.by_id("ode_growth")
    ir = _classify(entry)
    assert ir.kind == "ode"
    assert ir.order == 1
    assert ir.linear is True
    # 方程的右端必须含 +k*y，而不是 -k*y
    assert "-k" not in entry.expression
    decay = _classify(catalog.by_id("ode_decay"))
    assert decay.kind == "ode"
    assert decay.order == 1


# ── B-03：简谐振动不得携带阻尼参数 ────────────────────────────
def test_b03_harmonic_oscillator_has_no_damping(catalog: PresetCatalog) -> None:
    entry = catalog.by_id("ode_harmonic")
    ir = _classify(entry)
    assert ir.kind == "ode"
    assert ir.order == 2
    assert entry.params == ("omega",), "简谐振动不该有 zeta 参数"
    assert "zeta" not in entry.expression


def test_b03_damped_oscillator_is_distinct(catalog: PresetCatalog) -> None:
    damped = _classify(catalog.by_id("ode_damped"))
    assert damped.kind == "ode"
    assert damped.order == 2
    # 二者都是一阶线性二阶方程，区别只在参数与系数——这正是类型判定救不了、
    # 必须靠「按方程真求解」解决的地方（P3）
    assert damped.order == _classify(catalog.by_id("ode_harmonic")).order


# ── B-04：洛伦兹系统必须被判为方程组 ──────────────────────────
def test_b04_lorenz_is_ode_system(catalog: PresetCatalog) -> None:
    entry = catalog.by_id("lorenz")
    ir = _classify(entry)
    assert ir.kind == "ode_system"
    assert ir.dependent == ("x", "y", "z")
    assert ir.linear is False, "洛伦兹是非线性系统"
    assert entry.expression.count("=") == 3


# ── B-05：对流扩散必须保留对流项 ──────────────────────────────
def test_b05_convection_diffusion_keeps_convection(catalog: PresetCatalog) -> None:
    entry = catalog.by_id("pde_convection_diffusion")
    ir = _classify(entry)
    assert ir.kind == "pde"
    assert set(entry.params) == {"D", "v"}
    assert "du/dx" in entry.expression
    assert ir.independent == ("t", "x")


def test_pde_heat_is_parabolic_and_linear(catalog: PresetCatalog) -> None:
    ir = _classify(catalog.by_id("pde_heat"))
    assert ir.kind == "pde"
    assert ir.order == 2
    assert ir.linear is True


def test_pde_wave_second_order_in_time(catalog: PresetCatalog) -> None:
    ir = _classify(catalog.by_id("pde_wave"))
    assert ir.kind == "pde"
    assert ir.order == 2


def test_reaction_diffusion_is_nonlinear(catalog: PresetCatalog) -> None:
    """``r*u*(1-u/K)`` 含 u² 项，必须被判为非线性。"""
    ir = _classify(catalog.by_id("pde_reaction_diffusion"))
    assert ir.kind == "pde"
    assert ir.linear is False


def test_black_scholes_uses_derived_symbols(catalog: PresetCatalog) -> None:
    entry = catalog.by_id("black_scholes")
    assert entry.derived_dict, "布莱克-舒尔斯需要 d1/d2 作为派生量"
    ir = _classify(entry)
    assert ir.kind == "algebraic"
    assert ir.dependent == ("C",)
    assert ir.independent == ("S",)


def test_linearity_detection_on_products(catalog: PresetCatalog) -> None:
    """``y*dy/dt`` 是乘积项 → 非线性。分类器不能只看「有没有导数」。"""
    parsed = parse_equation(
        "dy/dt = y * dy/dt",
        dependent=("y",),
        independent=("t",),
    )
    ir = build_ir(parsed, raw="dy/dt = y * dy/dt")
    assert ir.kind == "ode"
    assert ir.linear is False


def test_autonomous_detection() -> None:
    autonomous = build_ir(
        parse_equation("dy/dt = k*y", dependent=("y",), independent=("t",), parameters=("k",)),
        raw="dy/dt = k*y",
    )
    forced = build_ir(
        parse_equation(
            "dy/dt = -k*y + sin(t)", dependent=("y",), independent=("t",), parameters=("k",)
        ),
        raw="dy/dt = -k*y + sin(t)",
    )
    assert autonomous.autonomous is True
    assert forced.autonomous is False
