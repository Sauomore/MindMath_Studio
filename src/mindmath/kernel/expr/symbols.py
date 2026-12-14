"""从表达式文本里识别标识符（方案 §6.2.4）。

拟合场景里用户只给模型 ``y = a*exp(-b*x)``，没有额外声明哪些是参数。
这里做一次**不看求值**的词法识别：把标识符收集出来，去掉函数名与常量，
剩下的就是待估参数。相比「先报未知符号错误、让用户补声明」，这样更顺手；
而安全性不受影响——真正的解析仍然走白名单校验。
"""

from __future__ import annotations

import re

from mindmath.kernel.expr.parser import ALLOWED_FUNCTIONS, CONSTANTS, normalize_math

__all__ = ["collect_identifiers", "infer_parameters"]

_IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

_RESERVED = frozenset(ALLOWED_FUNCTIONS) | frozenset(CONSTANTS) | {"x", "t", "e"}


def collect_identifiers(text: str) -> set[str]:
    """收集文本中出现的所有标识符（已去掉导数记号与常数名）。"""
    normalized = normalize_math(text)
    working = normalized.text
    # 导数记号会被归一化成 __deriv__(y, t, 2)，其参数里的变量名要保留，
    # 但记号本身与阶数不算标识符
    working = working.replace("__deriv__", " ")
    identifiers = set(_IDENTIFIER_RE.findall(working))
    return identifiers


def infer_parameters(
    text: str,
    *,
    dependent: tuple[str, ...] = ("y",),
    independent: tuple[str, ...] = ("x",),
) -> tuple[str, ...]:
    """推断表达式中的待估参数名。

    ``dependent`` 与 ``independent`` 里出现的名字会被排除；函数名、常量与
    导数记号同样排除。返回按字典序排列的元组，保证同一表达式总得到同一个顺序。
    """
    identifiers = collect_identifiers(text)
    excluded = set(dependent) | set(independent) | set(_RESERVED)
    candidates = {name for name in identifiers if name not in excluded and not name.isdigit()}
    return tuple(sorted(candidates))
