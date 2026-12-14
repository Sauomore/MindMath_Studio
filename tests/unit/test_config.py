"""配置与路径解析（§10.2 的单一职责）。"""

from __future__ import annotations

from pathlib import Path

from mindmath.config import (
    build_config,
    data_root,
    resolve_paths,
    resource_root,
    web_dist,
)


def test_resource_root_points_to_src() -> None:
    root = resource_root()
    assert (root / "mindmath" / "__init__.py").is_file()


def test_web_dist_is_inside_package() -> None:
    assert web_dist().name == "web_dist"
    assert web_dist().parent.name == "mindmath"


def test_resolve_paths_creates_directories(tmp_path: Path) -> None:
    paths = resolve_paths(tmp_path / "ws")
    for directory in (paths.root, paths.datasets, paths.cache, paths.logs, paths.exports):
        assert directory.is_dir()


def test_paths_derived_files(tmp_path: Path) -> None:
    paths = resolve_paths(tmp_path / "ws")
    assert paths.db_file.name == "workspace.sqlite3"
    assert paths.settings_file.name == "settings.json"


def test_build_config_defaults_to_loopback(tmp_path: Path) -> None:
    cfg = build_config(mode="web", data_dir=tmp_path / "d")
    # 安全基线：绝不默认监听全网卡（修正 S-02）
    assert cfg.host == "127.0.0.1"


def test_build_config_port_defaults(tmp_path: Path) -> None:
    desktop = build_config(mode="desktop", data_dir=tmp_path / "a")
    web = build_config(mode="web", data_dir=tmp_path / "b")
    assert desktop.port == 0, "桌面模式应让系统分配端口"
    assert web.port == 5000


def test_session_token_is_unique_per_config(tmp_path: Path) -> None:
    first = build_config(mode="web", data_dir=tmp_path / "x")
    second = build_config(mode="web", data_dir=tmp_path / "y")
    assert first.session_token != second.session_token
    assert len(first.session_token) >= 32


def test_index_url_contains_token(tmp_path: Path) -> None:
    cfg = build_config(mode="web", data_dir=tmp_path / "z", port=8123)
    assert cfg.base_url == "http://127.0.0.1:8123"
    assert cfg.session_token in cfg.index_url


def test_data_root_is_overridable_by_env(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert data_root() == tmp_path / "MindMath"
