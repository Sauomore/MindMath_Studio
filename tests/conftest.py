"""共享测试夹具。"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mindmath.api.app import create_app
from mindmath.config import AppConfig, build_config
from mindmath.storage import init_storage


@pytest.fixture
def cfg(tmp_path: Path) -> AppConfig:
    """隔离的数据目录：任何测试都不得触碰真实的 %LOCALAPPDATA%。"""
    return build_config(mode="web", data_dir=tmp_path / "data", port=0, log_level="WARNING")


@pytest.fixture
def app(cfg: AppConfig) -> FastAPI:
    # 先初始化存储：数据集服务要往 SQLite 写元数据
    init_storage(cfg)
    return create_app(cfg)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth(cfg: AppConfig) -> dict[str, str]:
    return {"X-MM-Token": cfg.session_token}


@pytest.fixture
def job_waiter(client: TestClient, auth: dict[str, str]) -> Callable[..., dict[str, Any]]:
    """返回一个「等待作业进入终态」的函数。

    作业在线程池里执行，测试必须显式等待。做成夹具而不是模块函数，
    是为了避免 `from tests.conftest import ...` 这种对 pytest 内部布局的依赖。
    """

    def _wait(job_id: str, *, timeout: float = 20.0) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        last: dict[str, Any] = {}
        while time.monotonic() < deadline:
            response = client.get(f"/api/v2/jobs/{job_id}", headers=auth)
            assert response.status_code == 200, response.text
            last = response.json()
            if last["state"] in {"succeeded", "failed", "cancelled"}:
                return last
            time.sleep(0.02)
        raise AssertionError(f"作业未在 {timeout}s 内完成，最后状态：{last}")

    return _wait
