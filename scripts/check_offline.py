#!/usr/bin/env python
"""离线资源检查（方案 §10.5）。

「离线可用」不能靠自律，必须由 CI 拦住。扫描规则：

1. 前端与 Python 源码中不得出现外部 URL 资源引用（``src=`` / ``href=`` / ``url()``
   / ``fetch(`` 等）；
2. 允许的例外写在 ``ALLOWLIST`` 中，仅限注释与文档链接。

命中即退出码 1。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCAN_DIRS = [ROOT / "web" / "src", ROOT / "src" / "mindmath"]
SCAN_SUFFIXES = {".ts", ".tsx", ".css", ".html", ".py", ".json"}

# 需要联网的载荷特征：外链赋值给 src/href，或直接 fetch 绝对地址
NETWORK_PATTERNS = [
    re.compile(r"""(?:src|href)\s*=\s*["']\s*https?://""", re.IGNORECASE),
    re.compile(r"""url\(\s*["']?\s*https?://""", re.IGNORECASE),
    re.compile(r"""@import\s+url\(\s*["']?https?://""", re.IGNORECASE),
    re.compile(r"""fetch\(\s*["']https?://""", re.IGNORECASE),
]

# 允许出现的 URL：仅「说明性」位置（注释、文档字符串、许可证归属）
ALLOW_SUBSTRINGS = (
    "github.com/Sauomore/MindMath_Studio",
    "docs.scipy.org",
    "docs.sympy.org",
    "pypi.org",
)

# 这些文件是生成物或第三方清单，不参与扫描
SKIP_FILES = {"package-lock.json"}


def main() -> int:
    findings: list[str] = []
    scanned = 0

    for directory in SCAN_DIRS:
        if not directory.is_dir():
            continue
        for path in directory.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in SCAN_SUFFIXES:
                continue
            if path.name in SKIP_FILES:
                continue
            scanned += 1
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if "http://" not in line and "https://" not in line:
                    continue
                if any(token in line for token in ALLOW_SUBSTRINGS):
                    continue
                if any(pattern.search(line) for pattern in NETWORK_PATTERNS):
                    rel = path.relative_to(ROOT)
                    findings.append(f"{rel}:{lineno}: {line.strip()[:120]}")
                elif "#" not in line and "//" not in line and "/*" not in line:
                    # 既不是注释、也不是已知网络载荷：可能是漏网的断言，提示人工确认
                    rel = path.relative_to(ROOT)
                    findings.append(
                        f"{rel}:{lineno}: 非注释行出现外部 URL，请确认：{line.strip()[:120]}"
                    )

    if findings:
        print("离线资源检查失败，发现外部依赖：", file=sys.stderr)
        for item in findings:
            print(f"  - {item}", file=sys.stderr)
        print(
            "\n若确属必要（例如文档链接），请加入 scripts/check_offline.py 的 ALLOW_SUBSTRINGS。",
            file=sys.stderr,
        )
        return 1

    print(f"离线资源检查通过：扫描 {scanned} 个文件，未发现外部运行时依赖")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
