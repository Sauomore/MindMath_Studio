#!/usr/bin/env python
"""i18n 完整性检查（方案 §9.5）。

三条规则，任一违反即以非零码退出：

1. 所有语言包的键集合必须**完全一致**（缺键会让界面回退显示原始 key）；
2. 键的插值变量必须一致（``{{count}}`` 在两语中都要出现）；
3. 语言包中不得存在未被使用的键（防止文案腐化）。

用 ``--check-unused`` 校验第 3 条（需要扫描源码，稍慢，默认关闭）。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCALES_DIR = ROOT / "web" / "src" / "i18n" / "locales"
WEB_SRC = ROOT / "web" / "src"

BASE_LANGUAGE = "zh-CN"
INTERPOLATION = re.compile(r"\{\{\s*(\w+)")
T_CALL = re.compile(r"""\bt\(\s*["'`]([^"'`]+)["'`]""")
T_TEMPLATE = re.compile(r"""\bt\(\s*`([^`]+)`""")


def flatten(node: object, prefix: str = "") -> dict[str, str]:
    flat: dict[str, str] = {}
    if isinstance(node, dict):
        for key, value in node.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            flat.update(flatten(value, path))
    else:
        flat[prefix] = "" if node is None else str(node)
    return flat


def load_locale(path: Path) -> dict[str, str]:
    return flatten(json.loads(path.read_text(encoding="utf-8")))


def collect_used_keys() -> set[str]:
    used: set[str] = set()
    for source in WEB_SRC.rglob("*.tsx"):
        text = source.read_text(encoding="utf-8")
        used.update(T_CALL.findall(text))
        for template in T_TEMPLATE.findall(text):
            # 只收集静态前缀模板（如 roadmap.${item}），用前缀匹配已在下面处理
            used.add(template)
    return used


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检查前端语言包一致性")
    parser.add_argument("--check-unused", action="store_true", help="同时检查未被使用的键")
    args = parser.parse_args(argv)

    files = sorted(LOCALES_DIR.glob("*.json"))
    if not files:
        print(f"未找到语言包: {LOCALES_DIR}", file=sys.stderr)
        return 2

    bundles = {path.stem: load_locale(path) for path in files}
    base = bundles.get(BASE_LANGUAGE)
    if base is None:
        print(f"缺少基准语言包 {BASE_LANGUAGE}.json", file=sys.stderr)
        return 2

    problems: list[str] = []

    for language, bundle in bundles.items():
        missing = sorted(set(base) - set(bundle))
        extra = sorted(set(bundle) - set(base))
        if missing:
            problems.append(f"[{language}] 缺少 {len(missing)} 个键: {', '.join(missing[:8])}")
        if extra:
            problems.append(f"[{language}] 多出 {len(extra)} 个键: {', '.join(extra[:8])}")

        for key in sorted(set(base) & set(bundle)):
            expected = set(INTERPOLATION.findall(base[key]))
            actual = set(INTERPOLATION.findall(bundle[key]))
            if expected != actual:
                problems.append(
                    f"[{language}] 键 {key} 的插值变量不一致: {sorted(expected)} vs {sorted(actual)}"
                )

    if args.check_unused:
        used = collect_used_keys()
        unused = sorted(
            key
            for key in base
            if not any(key == u or key.startswith(u.split("${")[0]) for u in used)
        )
        if unused:
            problems.append(f"未被使用的键 {len(unused)} 个: {', '.join(unused[:10])}")

    if problems:
        print("i18n 检查失败：", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1

    total = len(base)
    print(f"i18n 检查通过：{len(files)} 个语言包 × {total} 个键")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
