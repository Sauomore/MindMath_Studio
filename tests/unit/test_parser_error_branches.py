"""parser 的错误分支。

这些分支的价值不在于「覆盖率好看」，而在于**保证任何输入都得到结构化错误**：
用户随手敲错的东西不能变成 500，也不能变成未捕获的 ``SyntaxError``。
"""

from __future__ import annotations

import pytest

from mindmath.kernel.errors import (
    AmbiguousNotationError,
    ExprTooLargeError,
    IllegalConstructError,
    UnknownSymbolError,
    UnsupportedEquationError,
)
from mindmath.kernel.expr.parser import MAX_DEPTH, parse_expression


@pytest.mark.parametrize("payload", ["x +* 2", "(x + 1", "x *", "1 +"])
def test_syntax_errors_become_structured(payload: str) -> None:
    with pytest.raises(UnsupportedEquationError) as exc:
        parse_expression(payload, independent=("x",))
    assert exc.value.code == "UNSUPPORTED_EQUATION"


def test_function_without_arguments_rejected() -> None:
    with pytest.raises(IllegalConstructError):
        parse_expression("sin()", independent=("x",))


def test_keyword_argument_rejected() -> None:
    with pytest.raises(IllegalConstructError):
        parse_expression("sin(x=1)", independent=("x",))


def test_depth_limit_enforced() -> None:
    # 注意：纯括号不会产生嵌套 AST 节点（((x)) 就是 x），必须用真正的函数嵌套
    payload = "sqrt(" * (MAX_DEPTH + 4) + "x" + ")" * (MAX_DEPTH + 4)
    with pytest.raises(ExprTooLargeError):
        parse_expression(payload, independent=("x",))


def test_dependent_without_independent_is_ambiguous() -> None:
    with pytest.raises(AmbiguousNotationError):
        parse_expression("y", dependent=("y",), differentiated=("y",))


def test_unary_operators_supported() -> None:
    expression, _, _ = parse_expression("-x + +x", independent=("x",))
    assert expression == 0


def test_modulo_supported() -> None:
    expression, _, _ = parse_expression("x % 2", independent=("x",))
    assert str(expression) == "Mod(x, 2)"


def test_constants_available() -> None:
    expression, _, _ = parse_expression("pi + e", independent=("x",))
    assert expression.is_number


def test_constant_name_as_free_symbol_rejected() -> None:
    with pytest.raises(UnknownSymbolError):
        parse_expression("q + 1", independent=("x",))


def test_expression_mode_does_not_leak_statement_syntax() -> None:
    with pytest.raises((UnsupportedEquationError, IllegalConstructError)):
        parse_expression("x; import os", independent=("x",))


def test_walrus_operator_rejected() -> None:
    with pytest.raises((IllegalConstructError, UnsupportedEquationError)):
        parse_expression("(y := x)", independent=("x",))


def test_derived_may_reference_earlier_derived() -> None:
    """d2 = d1 - ... 是布莱克-舒尔斯的真实写法。"""
    expression, _, _ = parse_expression(
        "d1 + d2",
        independent=("S",),
        parameters=("K", "r", "T", "sigma"),
        derived={
            "d1": "(log(S / K) + r * T) / (sigma * sqrt(T))",
            "d2": "d1 - sigma * sqrt(T)",
        },
    )
    assert expression.free_symbols


def test_derived_referencing_later_derived_fails_clearly() -> None:
    with pytest.raises(UnknownSymbolError):
        parse_expression(
            "d1",
            independent=("S",),
            parameters=("K",),
            derived={"d1": "d2 + 1", "d2": "S / K"},
        )
