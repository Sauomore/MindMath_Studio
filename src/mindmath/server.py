"""HTTP 服务的启动、就绪探测与优雅关闭。

端口策略：不依赖 uvicorn 回读端口，而是**先探测可用端口**再绑定。
原因是回读 ``server.servers[0].sockets`` 需要处理 uvicorn 内部结构，
在不同版本间不稳定；本地桌面应用对「端口被抢占」的容忍度也足够高——
探测与绑定之间的竞态窗口极小，且失败时会重试。
"""

from __future__ import annotations

import logging
import socket
import threading
import time
import urllib.error
import urllib.request
from dataclasses import replace

import uvicorn
from fastapi import FastAPI

from mindmath.config import AppConfig

logger = logging.getLogger(__name__)

__all__ = ["ensure_port", "find_free_port", "make_server", "serve_in_thread", "wait_until_ready"]


def find_free_port(host: str = "127.0.0.1") -> int:
    """向系统申请一个当前空闲的端口并立即释放。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def ensure_port(cfg: AppConfig, attempts: int = 5) -> AppConfig:
    """把 ``port == 0`` 解析为具体端口。"""
    if cfg.port != 0:
        return cfg
    for _ in range(attempts):
        port = find_free_port(cfg.host)
        if not _port_in_use(cfg.host, port):
            return replace(cfg, port=port)
    raise RuntimeError("无法找到可用端口")


def _port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        return sock.connect_ex((host, port)) == 0


def make_server(app: FastAPI, cfg: AppConfig) -> uvicorn.Server:
    config = uvicorn.Config(
        app=app,
        host=cfg.host,
        port=cfg.port,
        log_level="info" if cfg.dev_mode else "warning",
        access_log=cfg.dev_mode,
        lifespan="on",
        # 桌面场景下不需要优雅关闭超时等待太久
        timeout_graceful_shutdown=5,
    )
    return uvicorn.Server(config)


def serve_in_thread(server: uvicorn.Server) -> threading.Thread:
    thread = threading.Thread(target=server.run, name="mindmath-http", daemon=True)
    thread.start()
    return thread


def wait_until_ready(cfg: AppConfig, timeout: float = 15.0) -> bool:
    """轮询 ``/health`` 直到就绪。失败返回 False，由调用方给出可读错误。"""
    url = f"{cfg.base_url}/api/v2/health"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as response:  # noqa: S310 - 固定回环地址
                if response.status == 200:
                    return True
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            time.sleep(0.1)
    logger.error("服务在 %.1f 秒内未就绪: %s", timeout, url)
    return False
