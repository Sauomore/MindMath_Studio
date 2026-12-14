# -*- mode: python ; coding: utf-8 -*-
"""MindMath Studio · PyInstaller 打包规格（one-folder）

设计取舍见方案 §10.3：

- **必须 one-folder**：one-file 每次启动都要把数百 MB 解压到临时目录，
  科学计算栈冷启动会超过 20 秒，且更易触发杀软扫描。
- **前端产物直接放进包内 ``mindmath/web_dist``**，与开发期路径完全一致，
  避免「开发能跑、装完就缺文件」。
- **Alembic 迁移脚本一并打包**：迁移路径由代码注入（见 storage/db.py），
  不依赖外部 alembic.ini。
- P0 期 ``console=True`` 以便 ``--selftest`` 输出可见；
  P5 改为 ``console=False`` 时需同时实现把自检结果写入文件的开关。
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

SPEC_DIR = Path(SPECPATH)  # type: ignore[name-defined]  # noqa: F821 - PyInstaller 注入
PROJECT_ROOT = SPEC_DIR.parent

datas: list[tuple[str, str]] = []
binaries: list[tuple[str, str]] = []
hiddenimports: list[str] = []

# ── 需要完整收集的第三方包（含其数据文件与隐藏导入）─────────────
for package in ("webview", "pythonnet", "clr_loader", "alembic", "uvicorn", "pydantic"):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

hiddenimports += collect_submodules("sqlalchemy.dialects")

# 必须显式收集本项目的全部子模块：Alembic 以「数据文件」形式执行
# _internal/mindmath/storage/migrations/env.py，其中的导入不会被静态分析发现。
# 漏掉任何一个（例如 models）都会导致打包后迁移失败。
hiddenimports += collect_submodules("mindmath")

hiddenimports += [
    "sqlite3",
    "sqlalchemy.dialects.sqlite",
    "sqlalchemy.dialects.sqlite.pysqlite",
    "uvicorn.loops.auto",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan.on",
]

# ── 项目自身数据 ────────────────────────────────────────────────
datas += [
    (str(PROJECT_ROOT / "src" / "mindmath" / "web_dist"), "mindmath/web_dist"),
    (
        str(PROJECT_ROOT / "src" / "mindmath" / "kernel" / "expr" / "catalog.json"),
        "mindmath/kernel/expr",
    ),
    (
        str(PROJECT_ROOT / "src" / "mindmath" / "storage" / "migrations"),
        "mindmath/storage/migrations",
    ),
]

# 显式排除开发期工具，避免把 200 MB 的 mypy/pytest 打进去
EXCLUDES = [
    "tkinter",
    "matplotlib",
    "PyQt5",
    "PyQt6",
    "PySide2",
    "PySide6",
    "IPython",
    "notebook",
    "jupyter_client",
    "pytest",
    "mypy",
    "ruff",
    "vulture",
    "coverage",
    "import_linter",
    "PyInstaller",
    "setuptools",
    "pip",
]

a = Analysis(  # noqa: F821 - PyInstaller 注入
    [str(PROJECT_ROOT / "src" / "mindmath" / "__main__.py")],
    pathex=[str(PROJECT_ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MindMathStudio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,          # UPX 会显著提高误报率，明确关闭
    console=True,       # P5 改为 False，并实现自检结果落盘
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(SPEC_DIR / "MMS.ico") if (SPEC_DIR / "MMS.ico").is_file() else None,
)

coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="MindMathStudio",
)
