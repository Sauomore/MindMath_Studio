"""共享测试夹具。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mindmath.api.app import create_app
from mindmath.config import AppConfig, build_config


@pytest.fixture
def cfg(tmp_path: Path) -> AppConfig:
    """隔离的数据目录：任何测试都不得触碰真实的 %LOCALAPPDATA%。"""
    return build_config(mode="web", data_dir=tmp_path / "data", port=0, log_level="WARNING")


@pytest.fixture
def app(cfg: AppConfig) -> FastAPI:
    return create_app(cfg)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth(cfg: AppConfig) -> dict[str, str]:
    return {"X-MM-Token": cfg.session_token}
