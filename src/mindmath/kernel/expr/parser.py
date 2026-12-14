"""安全表达式解析：文本 → SymPy 表达式（方案 §6.2）。

**全项目禁止 ``eval`` / ``exec`` / ``compile``**。本模块的做法是：

1. 把数学书写法归一化（``dy/dt``、``y'``、``∂²u/∂x²`` 统一成占位符）；
2. 用 ``ast.parse`` 只解析、不执行；
3. 遍历 AST 做**白名单**校验（禁止属性访问、下标、推导式等）；
4. 从 AST **纯构造** SymPy 表达式——不存在「拼出代码再执行」的环节。

第 4 步是关键：即便白名单有疏漏，也没有执行通道，攻击面在结构上被消除。
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from typing import Final

import sympy as sp

from mindmath.kernel.errors import (
    AmbiguousNotationError,
    ExprTooLargeError,
    IllegalConstructError,
    IllegalFunctionError,
    UnknownSymbolError,
    UnsupportedEquationError,
)

__all__ = [
    "ALLOWED_FUNCTIONS",
    "MAX_DEPTH",
    "MAX_NODES",
    "NormalizedText",
    "ParsedEquationSet",
    "normalize_math",
    "parse_equation",
    "parse_equation_set",
    "parse_expression",
]

# ── 限额（§6.11 第 6 条）──────────────────────────────────────
MAX_NODES: Final = 2000
MAX_DEPTH: Final = 64

DERIV_MARK = "__deriv__"

#: 允许调用的数学函数。不在表内的一律拒绝，而不是交给 SymPy 去猜。
ALLOWED_FUNCTIONS: Final[frozenset[str]] = frozenset(
    {
        "abs",
        "acos",
        "asin",
        "atan",
        "ceil",
        "cos",
        "cosh",
        "erf",
        "exp",
        "floor",
        "log",
        "log10",
        "max",
        "min",
        "N",
        "norm_cdf",
        "sign",
        "sin",
        "sinh",
        "sqrt",
        "tan",
        "tanh",
    }
)

_SYMPY_FUNCTIONS: Final[dict[str, object]] = {
    "abs": sp.Abs,
    "acos": sp.acos,
    "asin": sp.asin,
    "atan": sp.atan,
    "ceil": sp.ceiling,
    "cos": sp.cos,
    "cosh": sp.cosh,
    "erf": sp.erf,
    "exp": sp.exp,
    "floor": sp.floor,
    "log": sp.log,
    "log10": lambda value: sp.log(value, 10),
    "max": sp.Max,
    "min": sp.Min,
    # 标准正态累积分布函数：N(z) = (1 + erf(z/√2)) / 2
    "N": lambda value: (1 + sp.erf(value / sp.sqrt(2))) / 2,
    "norm_cdf": lambda value: (1 + sp.erf(value / sp.sqrt(2))) / 2,
    "sign": sp.sign,
    "sin": sp.sin,
    "sinh": sp.sinh,
    "sqrt": sp.sqrt,
    "tan": sp.tan,
    "tanh": sp.tanh,
}

#: 常量符号。``e`` 只有在不作为自由变量时才解释为自然常数。
CONSTANTS: Final[dict[str, sp.Expr]] = {"pi": sp.pi, "e": sp.E}

# ── 归一化用的正则 ────────────────────────────────────────────
_ORDER_CHARS = "23456789²³⁴⁵⁶⁷⁸⁹"
_SUPERSCRIPT_MAP = {
    "²": "2",
    "³": "3",
    "⁴": "4",
    "⁵": "5",
    "⁶": "6",
    "⁷": "7",
    "⁸": "8",
    "⁹": "9",
}

#: ``d²y/dx²``、``d2y/dt2``、``dy/dt``、``∂u/∂t`` 等写法。
_DERIV_RE = re.compile(
    rf"(?P<d1>[d∂])(?P<num_order>[{_ORDER_CHARS}])?\s*"
    rf"(?P<var>[A-Za-z_]\w*)\s*/\s*"
    rf"(?P<d2>[d∂])\s*(?P<indep>[A-Za-z_]\w*?)(?P<den_order>[{_ORDER_CHARS}])?"
)

#: ``y'``、``y''``、``y'''``。
#: 负向后顾 ``(?<![\w'])`` 用来避免把字符串字面量里的撇号当成导数记号
#: （如 ``open('x')`` 中的 ``x'``）。
_PRIME_RE = re.compile(r"(?<![\w'])(?P<var>[A-Za-z_]\w*)(?P<primes>'{1,3})(?![A-Za-z0-9_'{])")

_PLACEHOLDER = "_D{index}_"
_PLACEHOLDER_RE = re.compile(r"_D(\d+)_")

_TEXT_SUBSTITUTIONS: Final[tuple[tuple[str, str], ...]] = (
    ("−", "-"),
    ("–", "-"),
    ("·", "*"),
    ("×", "*"),
    ("÷", "/"),
    ("√", "sqrt"),
    ("π", "pi"),
    ("^", "**"),
)


@dataclass(frozen=True, slots=True)
class _Derivative:
    dependent: str
    independent: str
    order: int


@dataclass(frozen=True, slots=True)
class NormalizedText:
    """归一化结果。

    ``assumed_independent`` 非空表示我们用撇号写法（``y'``）推断出了自变量，
    调用方应当把这件事告诉用户——静默推断正是旧版的行为。
    """

    text: str
    derivatives: tuple[_Derivative, ...] = ()
    assumed_independent: str | None = None


def _order_value(raw: str | None) -> int | None:
    if not raw:
        return None
    return int(_SUPERSCRIPT_MAP.get(raw, raw))


def normalize_math(text: str, *, independent_hint: str | None = None) -> NormalizedText:
    """把常见数学书写法归一化为可解析的 Python 表达式（不含求值）。"""
    if not text or not text.strip():
        raise UnsupportedEquationError("表达式为空", field="expression")

    working = text.strip()
    for source, target in _TEXT_SUBSTITUTIONS:
        working = working.replace(source, target)

    # 含引号时先按「方程 / 表达式片段」逐段试解析：字符串字面量、属性访问这类
    # 写法在这里就能得到准确报错，而不是被下游的撇号规则误判成
    # 「导数记号缺自变量」。合法的撇号写法（y''）本来就解析不了，会落到归一化流程。
    if "'" in working or '"' in working:
        for segment in re.split(r"[;=]", working):
            if not segment.strip() or ("'" not in segment and '"' not in segment):
                continue
            try:
                early_tree: ast.AST | None = ast.parse(segment.strip(), mode="eval")
            except SyntaxError:
                early_tree = None
            if early_tree is not None:
                _validate_ast(early_tree)

    derivatives: list[_Derivative] = []
    assumed: str | None = None

    def _replace_derivative(match: re.Match[str]) -> str:
        num_order = _order_value(match.group("num_order"))
        den_order = _order_value(match.group("den_order"))
        dependent = match.group("var")
        independent = match.group("indep")
        # 分母若以阶数结尾，非贪婪分组已把它切出来；但若变量名本身含数字
        # （如 dx1/dt），den_order 会是 None，此时变量名保留数字。
        if num_order is not None and den_order is not None and num_order != den_order:
            raise UnsupportedEquationError(
                "导数阶数不一致",
                field="expression",
                detail={"numerator": num_order, "denominator": den_order},
                hint="分子与分母的阶数必须一致，例如 d2y/dt2，而不是 d2y/dt3。",
            )
        order = num_order if num_order is not None else (den_order or 1)
        derivatives.append(_Derivative(dependent, independent, order))
        return f" {_PLACEHOLDER.format(index=len(derivatives) - 1)} "

    working = _DERIV_RE.sub(_replace_derivative, working)

    if _PRIME_RE.search(working):
        if independent_hint is not None:
            independent = independent_hint
        else:
            # 撇号不写自变量，这是真正的歧义来源
            raise AmbiguousNotationError(
                "撇号写法缺少自变量",
                field="expression",
                hint="请改用 dy/dt 这类写法，或指明自变量（例如在参数里声明 t）。",
            )
        assumed = independent

        def _replace_prime(match: re.Match[str]) -> str:
            dependent = match.group("var")
            order = len(match.group("primes"))
            derivatives.append(_Derivative(dependent, independent, order))
            return f" {_PLACEHOLDER.format(index=len(derivatives) - 1)} "

        working = _PRIME_RE.sub(_replace_prime, working)

    if "'" in working or '"' in working:
        raise IllegalConstructError(
            "不支持字符串字面量",
            field="expression",
            hint="表达式只能包含数值、符号与白名单内的数学函数。",
        )

    # 剩余的上下标按幂处理（x² → x**2）
    for superscript, digit in _SUPERSCRIPT_MAP.items():
        working = working.replace(superscript, f"**{digit}")

    # 占位符 → 显式的 __deriv__(var, indep, order) 调用
    def _restore(match: re.Match[str]) -> str:
        derivative = derivatives[int(match.group(1))]
        return f"{DERIV_MARK}({derivative.dependent}, {derivative.independent}, {derivative.order})"

    working = _PLACEHOLDER_RE.sub(_restore, working)
    # 占位符替换会留下首尾空格；ast.parse 对行首缩进敏感，必须去掉
    return NormalizedText(
        text=working.strip(),
        derivatives=tuple(derivatives),
        assumed_independent=assumed,
    )


# ══════════════════════════════════════════════════════════════
#  AST 白名单
# ══════════════════════════════════════════════════════════════
_ALLOWED_NODES: Final[tuple[type[ast.AST], ...]] = (
    ast.Expression,
    ast.BinOp,
    ast.UnaryOp,
    ast.Constant,
    ast.Name,
    ast.Call,
    ast.Load,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.Pow,
    ast.Mod,
    ast.UAdd,
    ast.USub,
)


def _validate_ast(tree: ast.AST) -> None:
    """白名单校验。任何不在表内的节点类型一律拒绝。"""
    for count, node in enumerate(ast.walk(tree), start=1):
        if count > MAX_NODES:
            raise ExprTooLargeError(
                "表达式过于复杂",
                field="expression",
                detail={"nodes": count, "limit": MAX_NODES},
                hint="请拆分表达式，或改用自定义函数。",
            )
        if not isinstance(node, _ALLOWED_NODES):
            raise IllegalConstructError(
                "表达式中包含不支持的语法",
                field="expression",
                detail={"construct": type(node).__name__},
                hint="只支持四则运算、幂运算与白名单内的数学函数。",
            )
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float)):
            raise IllegalConstructError(
                "只支持数值常量",
                field="expression",
                detail={"value_type": type(node.value).__name__},
            )
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise IllegalConstructError(
                    "只能直接调用函数名",
                    field="expression",
                    detail={"call": getattr(node.func, "id", type(node.func).__name__)},
                    hint="形如 sin(x) 是允许的，sin(x).real 或 obj.method() 不被允许。",
                )
            name = node.func.id
            if name != DERIV_MARK and name not in ALLOWED_FUNCTIONS:
                raise IllegalFunctionError(
                    f"未知函数 {name!r}",
                    field="expression",
                    detail={"function": name, "available": sorted(ALLOWED_FUNCTIONS)},
                    hint="可用函数见 detail.available；若需要自定义函数请在 P4 之后通过插件提供。",
                )
            if node.keywords:
                raise IllegalConstructError("函数不支持关键字参数", field="expression")


def _depth_of(node: ast.AST, depth: int = 0) -> int:
    if depth > MAX_DEPTH:
        return depth
    deepest = depth
    for child in ast.iter_child_nodes(node):
        deepest = max(deepest, _depth_of(child, depth + 1))
    return deepest


@dataclass
class _SymbolTable:
    """符号解析表。

    关键区分：``declared`` 是「允许作为因变量出现的名字」，``dependent`` 是
    「实际出现在导数里、因而必须被当作函数的名字」。混为一谈会让
    ``y = a*exp(b*x)`` 里的 ``y`` 被解析成 ``y(x)``，代数方程就变成了函数方程。
    """

    declared: set[str] = field(default_factory=set)
    dependent: set[str] = field(default_factory=set)
    independent: set[str] = field(default_factory=set)
    parameters: set[str] = field(default_factory=set)
    derived: dict[str, sp.Expr] = field(default_factory=dict)
    _cache: dict[str, sp.Expr] = field(default_factory=dict)

    def contains(self, name: str) -> bool:
        return (
            name in self.declared
            or name in self.dependent
            or name in self.independent
            or name in self.parameters
            or name in self.derived
            or name in CONSTANTS
        )

    def resolve(self, name: str) -> sp.Expr:
        cached = self._cache.get(name)
        if cached is not None:
            return cached
        if name in self.dependent:
            if not self.independent:
                raise AmbiguousNotationError(
                    "无法把因变量表示为函数",
                    field="expression",
                    detail={"dependent": name, "independent": sorted(self.independent)},
                    hint="含导数的方程必须至少有一个自变量。",
                )
            # 多自变量（PDE）时按名字排序，保证多次构造得到同一个函数对象
            arguments = [sp.Symbol(symbol) for symbol in sorted(self.independent)]
            expression: sp.Expr = sp.Function(name)(*arguments)
        elif name in self.declared:
            # 声明为因变量但未出现导数：按普通符号处理（代数方程的左边）
            expression = sp.Symbol(name)
        elif name in self.independent or name in self.parameters:
            expression = sp.Symbol(name)
        elif name in self.derived:
            expression = self.derived[name]
        elif name in CONSTANTS:
            expression = CONSTANTS[name]
        else:
            raise UnknownSymbolError(
                f"未知符号 {name!r}",
                field="expression",
                detail={"symbol": name, "nerror": True},
                hint="请把该符号声明为参数，或检查拼写。",
            )
        self._cache[name] = expression
        return expression


def _build(node: ast.AST, symbols: _SymbolTable) -> sp.Expr:
    """从 AST 纯构造 SymPy 表达式。此函数不执行任何用户代码。"""
    if isinstance(node, ast.Expression):
        return _build(node.body, symbols)
    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, int):
            return sp.Integer(value)
        return sp.Float(value)
    if isinstance(node, ast.Name):
        return symbols.resolve(node.id)
    if isinstance(node, ast.UnaryOp):
        operand = _build(node.operand, symbols)
        if isinstance(node.op, ast.USub):
            return -operand
        if isinstance(node.op, ast.UAdd):
            return operand
        raise IllegalConstructError("不支持的一元运算", field="expression")
    if isinstance(node, ast.BinOp):
        left = _build(node.left, symbols)
        right = _build(node.right, symbols)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        if isinstance(node.op, ast.Pow):
            return left**right
        if isinstance(node.op, ast.Mod):
            return sp.Mod(left, right)
        raise IllegalConstructError("不支持的二元运算", field="expression")
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise IllegalConstructError("只能直接调用函数名", field="expression")
        name = node.func.id
        if name == DERIV_MARK:
            return _build_derivative(node, symbols)
        builder = _SYMPY_FUNCTIONS.get(name)
        if builder is None:
            raise IllegalFunctionError(f"未知函数 {name!r}", field="expression")
        args = [_build(argument, symbols) for argument in node.args]
        if not args:
            raise IllegalConstructError(f"函数 {name}() 缺少参数", field="expression")
        return builder(*args)  # type: ignore[operator]  # 表内均为可调用对象
    raise IllegalConstructError(
        "表达式包含不支持的语法",
        field="expression",
        detail={"node": type(node).__name__},
    )


def _build_derivative(node: ast.Call, symbols: _SymbolTable) -> sp.Expr:
    if len(node.args) != 3:
        raise IllegalConstructError("导数记号格式错误", field="expression")
    target, independent_node, order_node = node.args
    if not isinstance(target, ast.Name) or not isinstance(independent_node, ast.Name):
        raise IllegalConstructError("导数记号格式错误", field="expression")
    if not isinstance(order_node, ast.Constant) or not isinstance(order_node.value, int):
        raise IllegalConstructError("导数阶数必须是整数", field="expression")
    dependent = target.id
    independent = independent_node.id
    symbols.independent.add(independent)
    symbols.declared.add(dependent)
    symbols.dependent.add(dependent)
    symbols._cache.clear()
    # 必须走 resolve()，才能保证与未求导的出现（如 -k*y）是同一个函数对象
    function = symbols.resolve(dependent)
    return sp.Derivative(function, (sp.Symbol(independent), order_node.value))


# ══════════════════════════════════════════════════════════════
#  对外接口
# ══════════════════════════════════════════════════════════════
@dataclass(frozen=True, slots=True)
class ParsedEquationSet:
    """解析结果：一个方程或方程组。"""

    equations: tuple[sp.Eq, ...]
    dependent: tuple[str, ...]
    independent: tuple[str, ...]
    parameters: tuple[str, ...]
    warnings: tuple[str, ...] = ()

    @property
    def residual(self) -> sp.Expr:
        """把所有方程化为 ``expr = 0`` 后求和（单方程时即该项本身）。"""
        total = sp.Integer(0)
        for equation in self.equations:
            total += equation.lhs - equation.rhs
        return sp.expand(total)


def _parse_with_table(
    text: str,
    symbols: _SymbolTable,
    *,
    independent_hint: str | None = None,
) -> tuple[sp.Expr, NormalizedText]:
    """在既有符号表上解析一个表达式，允许引用表中已有的派生量。"""
    normalized = normalize_math(text, independent_hint=independent_hint)
    # 先把本次文本里出现的导数登记进符号表。否则像 ``omega**2 * y`` 这样
    # 在导数之后才出现 y 的项可能被当成未知符号，或构造出不同的函数对象。
    for derivative in normalized.derivatives:
        symbols.declared.add(derivative.dependent)
        symbols.dependent.add(derivative.dependent)
        symbols.independent.add(derivative.independent)
    symbols._cache.clear()

    try:
        tree = ast.parse(normalized.text, mode="eval")
    except SyntaxError as exc:
        # 用户输入语法错误必须变成结构化错误，而不是冒泡成 500
        raise UnsupportedEquationError(
            "表达式语法错误",
            field="expression",
            detail={"offset": exc.offset, "normalized": normalized.text},
            hint="请检查括号是否配对、运算符两侧是否缺少操作数。",
        ) from exc
    _validate_ast(tree)
    if _depth_of(tree) > MAX_DEPTH:
        raise ExprTooLargeError(
            "表达式嵌套过深",
            field="expression",
            detail={"limit": MAX_DEPTH},
        )
    return _build(tree, symbols), normalized


def parse_expression(
    text: str,
    *,
    dependent: tuple[str, ...] = (),
    differentiated: tuple[str, ...] = (),
    independent: tuple[str, ...] = (),
    parameters: tuple[str, ...] = (),
    derived: dict[str, str] | None = None,
    independent_hint: str | None = None,
) -> tuple[sp.Expr, NormalizedText, _SymbolTable]:
    """解析单个表达式（不含等号）。

    ``derived`` 中的名字可以引用**在它之前**定义好的派生量（字典顺序），
    例如 ``d1`` 先于引用它的 ``d2``（见预设方程 black_scholes）。

    ``dependent`` 允许作为因变量的名字；``differentiated`` 是其中**确实出现在
    导数里**的子集——只有后者会被当作函数。方程组场景下由调用方统一传入，
    否则「第一个方程里出现的 y」与「第二个方程里求导的 y」会解析成不同的东西。
    """
    symbols = _SymbolTable(
        declared=set(dependent) | set(differentiated),
        dependent=set(differentiated),
        independent=set(independent),
        parameters=set(parameters),
    )
    # 派生量必须先建好：主表达式（如布莱克-舒尔斯的 N(d1)）依赖它们
    for name, derived_text in (derived or {}).items():
        derived_expression, _ = _parse_with_table(
            derived_text, symbols, independent_hint=independent_hint
        )
        symbols.derived[name] = derived_expression
        symbols._cache.clear()

    expression, normalized = _parse_with_table(text, symbols, independent_hint=independent_hint)

    # 解析后才知道哪些符号是因变量（出现在导数里的）
    unresolved = {
        str(symbol) for symbol in expression.atoms(sp.Symbol) if not symbols.contains(str(symbol))
    }
    if unresolved:
        raise UnknownSymbolError(
            f"表达式包含未声明的符号：{', '.join(sorted(unresolved))}",
            field="expression",
            detail={"symbols": sorted(unresolved)},
            hint="请把未知符号声明为参数，或检查拼写。",
        )

    return expression, normalized, symbols


def _split_equations(text: str) -> list[str]:
    """按 ``;`` 或换行分隔方程组。"""
    parts = [part.strip() for part in re.split(r"[;\n]", text) if part.strip()]
    if not parts:
        raise UnsupportedEquationError("表达式为空", field="expression")
    return parts


def parse_equation(
    text: str,
    *,
    dependent: tuple[str, ...] = (),
    independent: tuple[str, ...] = (),
    parameters: tuple[str, ...] = (),
    derived: dict[str, str] | None = None,
    independent_hint: str | None = None,
) -> ParsedEquationSet:
    """解析一个方程或方程组（可能含 ``=`` 与 ``;``）。"""
    warnings: list[str] = []
    equations: list[sp.Eq] = []

    # 先整体扫一遍导数记号，得到全部因变量与自变量。
    # 方程组里 ``dy/dt = x*(rho-z)-y`` 这类跨方程引用要求先把 x、y、z 都登记上，
    # 否则第二个方程会把 x 当成未知符号。
    scanned = normalize_math(text, independent_hint=independent_hint)
    differentiated: set[str] = {item.dependent for item in scanned.derivatives}
    dependencies: set[str] = set(dependent) | differentiated
    independents: set[str] = set(independent) | {item.independent for item in scanned.derivatives}
    params: set[str] = set(parameters)

    for part in _split_equations(text):
        if part.count("=") > 1:
            raise UnsupportedEquationError(
                "一个方程只能有一个等号",
                field="expression",
                detail={"part": part},
                hint="方程组请用分号分隔，例如 dx/dt = ...; dy/dt = ...",
            )
        if "=" in part:
            left_text, right_text = part.split("=", 1)
        else:
            # 裸表达式按「expr = 0」理解，而不是「0 = expr」。
            # 两者在残差上差一个负号：事件检测靠符号判断穿越方向，
            # 若残差整体变号，「由正到负」会被读成「由负到正」。
            left_text, right_text = part, "0"

        left, normalized_left, symbols_left = parse_expression(
            left_text,
            dependent=tuple(dependencies),
            differentiated=tuple(differentiated),
            independent=tuple(independents),
            parameters=tuple(params),
            derived=derived,
            independent_hint=independent_hint,
        )
        right, normalized_right, symbols_right = parse_expression(
            right_text,
            dependent=tuple(symbols_left.declared | symbols_left.dependent),
            differentiated=tuple(symbols_left.dependent),
            independent=tuple(symbols_left.independent),
            parameters=tuple(params | symbols_left.parameters),
            derived=derived,
            independent_hint=independent_hint,
        )

        differentiated |= symbols_left.dependent | symbols_right.dependent
        dependencies |= symbols_left.declared | symbols_right.declared
        independents |= symbols_left.independent | symbols_right.independent
        params |= symbols_left.parameters | symbols_right.parameters

        for normalized in (normalized_left, normalized_right):
            if normalized.assumed_independent and normalized.assumed_independent not in warnings:
                warnings.append(f"撇号写法未指明自变量，已按 {normalized.assumed_independent} 解释")

        # evaluate=False：否则像 0 = 5 这种「恒假」方程会被 sympy 直接化简成 False，
        # 丢失结构，后续 build_ir 拿不到 lhs/rhs
        equations.append(sp.Eq(left, right, evaluate=False))

    return ParsedEquationSet(
        equations=tuple(equations),
        dependent=tuple(sorted(dependencies)),
        independent=tuple(sorted(independents)),
        parameters=tuple(sorted(params - dependencies - independents)),
        warnings=tuple(warnings),
    )


def parse_equation_set(
    text: str,
    *,
    dependent: tuple[str, ...] = (),
    independent: tuple[str, ...] = (),
    parameters: tuple[str, ...] = (),
    derived: dict[str, str] | None = None,
    independent_hint: str | None = None,
) -> ParsedEquationSet:
    """``parse_equation`` 的别名，语义更贴近「可能包含多个方程」。"""
    return parse_equation(
        text,
        dependent=dependent,
        independent=independent,
        parameters=parameters,
        derived=derived,
        independent_hint=independent_hint,
    )
