"""应用配置与路径解析。

本模块是**唯一**被允许计算路径的地方（方案 §10.2）。任何其它模块需要读写文件，
都必须经由 :func:`resource_root` / :func:`web_dist` / :func:`data_root` 得到路径，
不得自行拼接 ``sys._MEIPASS`` 或环境变量——那是「开发能跑、装完就缺文件」的根源。
"""

from __future__ import annotations

import os
import secrets
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

RunMode = Literal["desktop", "web", "selftest"]

_PACKAGE_ROOT = Path(__file__).resolve().parent  # …/src/mindmath
_SRC_ROOT = _PACKAGE_ROOT.parent  # …/src


def resource_root() -> Path:
    """只读资源根。

    开发时是 ``src/``；PyInstaller 打包后是 ``sys._MEIPASS``。
    """
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass is None:  # pragma: no cover - 仅在异常打包形态下出现
            raise RuntimeError("冻结形态下缺少 sys._MEIPASS")
        return Path(meipass)
    return _SRC_ROOT


def web_dist() -> Path:
    """前端构建产物目录（Vite 的 outDir 指向此处）。"""
    return _PACKAGE_ROOT / "web_dist"


def assets_dir() -> Path:
    """只读静态资源（预设方程目录等）。"""
    return _PACKAGE_ROOT / "assets"


def data_root(portable: bool = False) -> Path:
    """可写数据根。

    - 便携模式：exe 同级 ``data/``（便于 U 盘携带）
    - 默认：``%LOCALAPPDATA%\\MindMath``

    绝不放安装目录——``Program Files`` 对普通用户不可写。
    """
    if portable:
        return Path(sys.executable).resolve().parent / "data"
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "MindMath"
    return Path.home() / ".mindmath"  # 非 Windows 的兜底


@dataclass(frozen=True, slots=True)
class Paths:
    """一次解析、处处复用。"""

    root: Path
    datasets: Path
    cache: Path
    logs: Path
    exports: Path

    @property
    def db_file(self) -> Path:
        return self.root / "workspace.sqlite3"

    @property
    def settings_file(self) -> Path:
        return self.root / "settings.json"

    def ensure(self) -> None:
        for d in (self.root, self.datasets, self.cache, self.logs, self.exports):
            d.mkdir(parents=True, exist_ok=True)


def resolve_paths(root: Path, *, create: bool = True) -> Paths:
    paths = Paths(
        root=root,
        datasets=root / "datasets",
        cache=root / "cache",
        logs=root / "logs",
        exports=root / "exports",
    )
    if create:
        paths.ensure()
    return paths


@dataclass(frozen=True, slots=True)
class AppConfig:
    """运行期不可变配置。由 :func:`build_config` 构造。"""

    mode: RunMode
    paths: Paths
    host: str = "127.0.0.1"
    port: int = 0  # 0 = 由系统分配
    dev_mode: bool = False
    log_level: str = "INFO"
    session_token: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    portable: bool = False
    # DuckDB 资源上限：本地桌面工具不应吃满内存（方案 §7.2）
    duck_memory_limit: str = "2GB"
    duck_threads: int = 4
    # 单次导入的字节上限，防止误传超大文件耗尽磁盘
    max_import_bytes: int = 8 * 1024**3

    # ── 派生属性 ────────────────────────────────────────────────
    @property
    def is_desktop(self) -> bool:
        return self.mode == "desktop"

    @property
    def datasets_dir(self) -> Path:
        return self.paths.datasets

    @property
    def staging_dir(self) -> Path:
        """导入转码的临时目录；导入结束即清理。"""
        return self.paths.cache / "staging"

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def index_url(self) -> str:
        """桌面外壳加载的地址：带上一次性令牌，前端启动时自动注入请求头。"""
        return f"{self.base_url}/?token={self.session_token}"


def build_config(
    *,
    mode: RunMode = "desktop",
    data_dir: str | os.PathLike[str] | None = None,
    portable: bool = False,
    host: str | None = None,
    port: int | None = None,
    dev_mode: bool = False,
    log_level: str = "INFO",
) -> AppConfig:
    """按命令行参数构造配置。路径在此时被解析并创建。"""
    root = Path(data_dir) if data_dir is not None else data_root(portable)
    paths = resolve_paths(root)
    return AppConfig(
        mode=mode,
        paths=paths,
        # 安全基线：只监听回环地址（修正旧版 0.0.0.0 + debug 的 S-02）
        host=host or "127.0.0.1",
        port=port if port is not None else (5000 if mode == "web" else 0),
        dev_mode=dev_mode,
        log_level=log_level.upper(),
        portable=portable,
    )
