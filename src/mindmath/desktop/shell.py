"""pywebview 窗口。

外壳层不承载任何业务逻辑——它只负责：开窗、加载本地地址、把关闭事件交给编排层。
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from mindmath import APP_NAME, __version__
from mindmath.config import AppConfig

logger = logging.getLogger(__name__)

__all__ = ["run_desktop"]

WINDOW_TITLE = f"{APP_NAME} {__version__}"
DEFAULT_SIZE = (1440, 900)
MIN_SIZE = (1180, 720)


def run_desktop(cfg: AppConfig) -> int:
    """打开桌面窗口并阻塞到用户关闭。返回进程退出码。"""
    try:
        import webview
    except ImportError:  # pragma: no cover - 仅在非 Windows 或依赖缺失时
        logger.error("pywebview 不可用；请改用 `mindmath --web` 在浏览器中运行")
        return 4

    closed = False

    def _on_closing(*_args: object) -> None:
        nonlocal closed
        if not closed:
            closed = True
            logger.info("窗口关闭事件，开始退出编排")

    window = webview.create_window(
        title=WINDOW_TITLE,
        url=cfg.index_url,
        width=DEFAULT_SIZE[0],
        height=DEFAULT_SIZE[1],
        min_size=MIN_SIZE,
        background_color="#f5f9fc",
        text_select=True,
        confirm_close=False,
    )
    assert window is not None
    window.events.closing += _on_closing

    webview.start(
        gui="edgechromium",
        debug=cfg.dev_mode,
        private_mode=False,
        storage_path=str(cfg.paths.cache),
    )
    return 0


def supports_desktop() -> bool:
    """当前环境是否可能开窗（用于 --selftest 与错误提示）。"""
    try:
        import webview  # noqa: F401
    except ImportError:
        return False
    return True


OnClosed = Callable[[], None]
