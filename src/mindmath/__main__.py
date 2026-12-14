"""命令行入口 —— 三种运行模式（方案 §4.5）。

.. code-block:: powershell

    python -m mindmath              # 桌面模式：pywebview 开窗
    python -m mindmath --web        # 浏览器模式：仅起 HTTP 服务
    python -m mindmath --selftest   # 自检模式：跑完即退出，供 CI 与打包验收
"""

from __future__ import annotations

import argparse
import logging
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path

from fastapi import FastAPI

from mindmath import APP_NAME, __version__
from mindmath.api.app import create_app
from mindmath.config import AppConfig, RunMode, build_config
from mindmath.desktop.single_instance import SingleInstance
from mindmath.logging import setup_logging
from mindmath.server import ensure_port, make_server, serve_in_thread, wait_until_ready
from mindmath.services.diagnostics import DiagnosticsService
from mindmath.storage import init_storage

logger = logging.getLogger("mindmath")

EXIT_OK = 0
EXIT_SELFTEST_FAILED = 1
EXIT_USAGE = 2
EXIT_ALREADY_RUNNING = 3
EXIT_NO_DESKTOP = 4
EXIT_NOT_READY = 5


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mindmath",
        description=f"{APP_NAME} {__version__} —— 科研级桌面科学计算平台",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--web", action="store_true", help="以浏览器模式运行（不创建窗口）")
    mode.add_argument("--selftest", action="store_true", help="运行自检并退出，供 CI / 打包验收")

    parser.add_argument(
        "--portable", action="store_true", help="便携模式：数据目录放在可执行文件同级 data/"
    )
    parser.add_argument("--data-dir", type=Path, default=None, help="覆盖数据目录（优先级最高）")
    parser.add_argument("--host", default=None, help="监听地址，默认 127.0.0.1（不接受 0.0.0.0）")
    parser.add_argument("--port", type=int, default=None, help="监听端口，桌面模式默认由系统分配")
    parser.add_argument("--dev", action="store_true", help="开发模式：开启 API 文档与访问日志")
    parser.add_argument("--log-level", default="INFO", help="日志级别，默认 INFO")
    parser.add_argument("--no-browser", action="store_true", help="浏览器模式下不自动打开浏览器")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="自检时要求前端产物存在（打包冒烟应启用）",
    )
    parser.add_argument("--version", action="store_true", help="打印版本号并退出")
    return parser


def _resolve_mode(args: argparse.Namespace) -> RunMode:
    if args.selftest:
        return "selftest"
    if args.web:
        return "web"
    return "desktop"


def _run_selftest(cfg: AppConfig, *, require_web_dist: bool) -> int:
    schema = init_storage(cfg)
    diagnostics = DiagnosticsService(cfg)
    report = diagnostics.run_selftest(require_web_dist=require_web_dist)

    print()
    print(f"  {APP_NAME} {__version__} · 自检 / Self-test")
    print(f"  数据目录 / Data: {cfg.paths.root}")
    print("  " + "─" * 74)
    for check in report.checks:
        mark = "OK  " if check.ok else "FAIL"
        print(f"  [{mark}] {check.name:<26} {check.detail}")
    print("  " + "─" * 74)
    print(f"  schema={schema}  结果: {'通过 / PASS' if report.ok else '失败 / FAIL'}")
    print()
    return EXIT_OK if report.ok else EXIT_SELFTEST_FAILED


def _run_web(cfg: AppConfig, app: FastAPI, *, open_browser: bool) -> int:
    server = make_server(app, cfg)
    url = cfg.index_url
    # flush=True 是契约的一部分：e2e 夹具与启动器通过解析输出取得端口与令牌（§11.7）。
    # 重定向 stdout 时 Python 默认全缓冲，若不 flush，调用方将永远等不到这一行。
    print(f"\n  {APP_NAME} {__version__} 已就绪 / ready", flush=True)
    print(f"  {url}\n", flush=True)
    # 机器可读行刻意保持纯 ASCII：中文 Windows 的代码页会把中文行解成乱码，
    # 若夹具依赖中文行解析，测试会在不同区域设置下随机失败。
    print(f"MINDMATH_READY url={url}", flush=True)
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.run()
    except KeyboardInterrupt:  # pragma: no cover - 交互式路径
        logger.info("收到中断信号，正在关闭")
    return EXIT_OK


def _run_desktop(cfg: AppConfig, app: FastAPI) -> int:
    from mindmath.desktop.shell import run_desktop, supports_desktop

    if not supports_desktop():
        print(
            "  无法创建桌面窗口：缺少 pywebview。请改用 `mindmath --web` 在浏览器中运行。",
            file=sys.stderr,
        )
        return EXIT_NO_DESKTOP

    server = make_server(app, cfg)
    thread = serve_in_thread(server)
    try:
        if not wait_until_ready(cfg):
            print("  服务未能在超时内就绪，请查看日志。", file=sys.stderr)
            return EXIT_NOT_READY
        logger.info("窗口即将打开: %s", cfg.base_url)
        return run_desktop(cfg)
    finally:
        # 退出编排（§4.2）：先停止接受请求，再等待线程收敛。
        server.should_exit = True
        thread.join(timeout=6.0)
        logger.info("已退出")


def main(argv: list[str] | None = None) -> int:
    # 中文 Windows 的控制台默认是 GBK，直接打印「─」「²」等字符会抛
    # UnicodeEncodeError 并让进程崩溃（打包产物尤其明显）。
    # 统一把标准流切到 UTF-8，并对无法编码的字符降级替换而不是中断。
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")

    parser = build_parser()
    args = parser.parse_args(argv)

    if args.version:
        print(f"{APP_NAME} {__version__}")
        return EXIT_OK

    mode = _resolve_mode(args)
    data_dir = args.data_dir
    if mode == "selftest" and data_dir is None:
        # 自检不触碰用户工作区：默认使用一次性临时目录
        data_dir = Path(tempfile.mkdtemp(prefix="mindmath-selftest-"))

    cfg = build_config(
        mode=mode,
        data_dir=data_dir,
        portable=args.portable,
        host=args.host,
        port=args.port,
        dev_mode=args.dev,
        log_level=args.log_level,
    )
    setup_logging(level=cfg.log_level, log_dir=cfg.paths.logs)

    if args.host and args.host not in {"127.0.0.1", "localhost"}:
        # 安全基线：旧版监听 0.0.0.0 且开启 debug，构成可远程利用的面（S-02）。
        print(
            "  为安全起见，v2.0 仅允许监听回环地址（127.0.0.1）。"
            "局域网共享需作为独立特性设计（认证 + TLS + 审计）。",
            file=sys.stderr,
        )
        return EXIT_USAGE

    logger.info(
        "%s %s 启动 · 模式=%s · 数据目录=%s", APP_NAME, __version__, cfg.mode, cfg.paths.root
    )

    if mode == "selftest":
        return _run_selftest(cfg, require_web_dist=args.strict)

    lock = SingleInstance(cfg.paths.root)
    if not lock.acquire():
        print(
            f"  已有实例在使用该工作区：{cfg.paths.root}\n  请先关闭已运行的 MindMath Studio。",
            file=sys.stderr,
        )
        return EXIT_ALREADY_RUNNING

    try:
        if init_storage(cfg) == 0:
            logger.warning("数据库迁移未完成，将以只读诊断模式继续")
        cfg = ensure_port(cfg)
        app = create_app(cfg)
        if mode == "web":
            return _run_web(cfg, app, open_browser=not args.no_browser)
        return _run_desktop(cfg, app)
    finally:
        lock.release()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
