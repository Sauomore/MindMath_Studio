#!/usr/bin/env python
"""导出 OpenAPI 契约快照到 ``docs/openapi.json``（方案 §4.4）。

为什么要把生成物入库：

- 前端 TS 客户端由它生成，契约快照是两侧的**唯一事实来源**；
- CI 会比对「运行中的 schema」与「入库的快照」，从而在破坏性变更合入前拦截。

用法::

    python scripts/gen_openapi.py           # 写入 docs/openapi.json
    python scripts/gen_openapi.py --check   # 只比对，不一致则退出码 1（CI 用）
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from mindmath.api.app import create_app  # noqa: E402
from mindmath.config import build_config  # noqa: E402

TARGET = ROOT / "docs" / "openapi.json"


def render() -> str:
    """以开发模式构造应用（否则 openapi_url 被关闭）。"""
    with tempfile.TemporaryDirectory(prefix="mindmath-openapi-") as tmp:
        cfg = build_config(mode="web", data_dir=Path(tmp), port=0, dev_mode=True)
        app = create_app(cfg)
        schema = app.openapi()
    return json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="只比对，不写入")
    args = parser.parse_args(argv)

    current = render()

    if args.check:
        if not TARGET.is_file():
            print(f"缺少契约快照 {TARGET}，请先运行 python scripts/gen_openapi.py", file=sys.stderr)
            return 1
        if TARGET.read_text(encoding="utf-8") != current:
            print(
                "OpenAPI 契约快照过期。这是一个破坏性变更信号——\n"
                "若确认要变更契约，请运行 python scripts/gen_openapi.py 并提交结果。",
                file=sys.stderr,
            )
            return 1
        print("OpenAPI 契约快照与运行时一致")
        return 0

    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(current, encoding="utf-8")
    paths = len(json.loads(current).get("paths", {}))
    print(f"已写入 {TARGET}（{paths} 个路径）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
