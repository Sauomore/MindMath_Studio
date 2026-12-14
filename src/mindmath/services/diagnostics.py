"""诊断服务：为 ``/health`` 与 ``--selftest`` 提供统一的自检快照。

它是 api 层了解内核与存储状态的**唯一**入口——api 不直接 import kernel 或 storage，
以此保持分层（§4.3）。
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from functools import cached_property

from mindmath import __version__
from mindmath.config import AppConfig, web_dist
from mindmath.kernel.errors import UndefinedStatisticError
from mindmath.kernel.expr.catalog import PresetCatalog, load_catalog
from mindmath.kernel.metrics import aic, r2_score, rmse
from mindmath.storage import get_schema_revision

logger = logging.getLogger(__name__)

__all__ = ["DiagnosticsService", "HealthSnapshot", "SelfTestReport"]


@dataclass(frozen=True, slots=True)
class HealthSnapshot:
    version: str
    mode: str
    data_root: str
    db_schema: int
    web_dist: bool
    preset_equations: int
    uptime_s: float


@dataclass(frozen=True, slots=True)
class SelfTestCheck:
    name: str
    ok: bool
    detail: str


@dataclass(frozen=True, slots=True)
class SelfTestReport:
    checks: tuple[SelfTestCheck, ...]

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)


class DiagnosticsService:
    """进程级单例，持有启动时刻与已加载的目录。"""

    def __init__(self, cfg: AppConfig) -> None:
        self._cfg = cfg
        self._started = time.monotonic()

    @cached_property
    def catalog(self) -> PresetCatalog:
        return load_catalog()

    @property
    def uptime_s(self) -> float:
        return time.monotonic() - self._started

    def snapshot(self) -> HealthSnapshot:
        return HealthSnapshot(
            version=__version__,
            mode=self._cfg.mode,
            data_root=str(self._cfg.paths.root),
            db_schema=get_schema_revision(),
            web_dist=(web_dist() / "index.html").is_file(),
            preset_equations=len(self.catalog),
            uptime_s=round(self.uptime_s, 3),
        )

    # ── 自检 ────────────────────────────────────────────────────
    def run_selftest(self, *, require_web_dist: bool = False) -> SelfTestReport:
        """打包冒烟的判据（§10.3.2）。返回结构化结果，由调用方决定退出码。"""
        checks: list[SelfTestCheck] = []

        checks.append(SelfTestCheck("版本号", bool(__version__), __version__))

        try:
            catalog = self.catalog
            counts = catalog.categories()
            checks.append(
                SelfTestCheck(
                    "预设方程目录",
                    len(catalog) > 0,
                    f"{len(catalog)} 条 · "
                    + " / ".join(f"{k}:{v}" for k, v in sorted(counts.items())),
                )
            )
        except Exception as exc:
            checks.append(SelfTestCheck("预设方程目录", False, f"加载失败: {exc}"))

        schema = get_schema_revision()
        checks.append(
            SelfTestCheck(
                "SQLite schema",
                schema > 0,
                f"版本 {schema}" if schema > 0 else "未迁移（存储层未初始化）",
            )
        )

        dist_ok = (web_dist() / "index.html").is_file()
        checks.append(
            SelfTestCheck(
                "前端产物",
                dist_ok or not require_web_dist,
                "已找到 index.html" if dist_ok else f"缺失（{web_dist()}）；请先执行前端构建",
            )
        )

        checks.append(self._duckdb_check())
        checks.append(self._kernel_check())
        checks.append(self._ode_check())
        checks.append(self._fit_check())
        checks.extend(self._golden_metric_checks())
        return SelfTestReport(checks=tuple(checks))

    @staticmethod
    def _ode_check() -> SelfTestCheck:
        """真跑一次初值问题：验证 scipy 的求解器在打包后可用。

        只 import scipy 不够——``solve_ivp`` 会按方法名动态加载子模块，
        这正是 PyInstaller 静态分析容易漏收的地方。
        """
        try:
            import math

            from mindmath.kernel.ode.solve import OdeRequest, solve_ode

            solution = solve_ode(
                OdeRequest("dy/dt = k * y", (0.0, 1.0), (1.0,), {"k": 1.0}, points=21)
            )
            end_value = solution.series("y")[-1]
            ok = abs(end_value - math.e) < 1e-4
            return SelfTestCheck(
                "ODE 求解器",
                ok,
                f"{solution.method_used} y(1)={end_value:.6f} (e={math.e:.6f})",
            )
        except Exception as exc:
            return SelfTestCheck("ODE 求解器", False, f"不可用: {exc}")

    @staticmethod
    def _fit_check() -> SelfTestCheck:
        """真跑一次最小二乘拟合：验证 scipy.optimize 与统计量在打包后可用。"""
        try:
            from mindmath.kernel.fitting.solve import FitRequest, fit_model

            x = [0.0, 0.5, 1.0, 1.5, 2.0]
            y = [2.0 * value + 1.0 for value in x]
            result = fit_model(FitRequest(model="y = m * x + c", x=x, y=y))
            ok = abs(result.parameter("m").value - 2.0) < 1e-6
            return SelfTestCheck(
                "拟合引擎",
                ok,
                f"m={result.parameter('m').value:.6f} c={result.parameter('c').value:.6f}",
            )
        except Exception as exc:
            return SelfTestCheck("拟合引擎", False, f"不可用: {exc}")

    @staticmethod
    def _kernel_check() -> SelfTestCheck:
        """安全解析器往返：确认 SymPy 及其依赖在打包后仍可用。

        sympy/scipy 带大量动态导入，是 PyInstaller 最容易漏收的一类依赖，
        因此这里不只 import，而是真跑一遍分类。
        """
        try:
            from mindmath.kernel.expr.ir import build_ir
            from mindmath.kernel.expr.parser import parse_equation

            parsed = parse_equation(
                "dy/dt = -k * y", dependent=("y",), independent=("t",), parameters=("k",)
            )
            ir = build_ir(parsed, raw="dy/dt = -k * y")
            ok = ir.kind == "ode" and ir.order == 1
            return SelfTestCheck("表达式内核", ok, f"sympy 分类 -> {ir.kind}/阶 {ir.order}")
        except Exception as exc:
            return SelfTestCheck("表达式内核", False, f"不可用: {exc}")

    @staticmethod
    def _duckdb_check() -> SelfTestCheck:
        """DuckDB 往返：打包后最容易缺的就是这类带原生二进制的依赖。"""
        try:
            import duckdb

            connection = duckdb.connect(":memory:")
            try:
                connection.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1),(2),(3)) v(x)")
                row = connection.execute("SELECT count(*) FROM t").fetchone()
            finally:
                connection.close()
            ok = bool(row and row[0] == 3)
            return SelfTestCheck("DuckDB 引擎", ok, f"duckdb {duckdb.__version__}")
        except Exception as exc:
            return SelfTestCheck("DuckDB 引擎", False, f"不可用: {exc}")

    @staticmethod
    def _golden_metric_checks() -> list[SelfTestCheck]:
        """三条黄金用例：数值统计量的可信基线（P0 期的可执行正确性证据）。"""
        results: list[SelfTestCheck] = []

        # ① 完美拟合 → R² 恰为 1
        ys = [1.0, 2.0, 3.0, 4.0]
        try:
            value = r2_score(ys, ys)
            results.append(
                SelfTestCheck("黄金① R²(完美拟合)=1", abs(value - 1.0) < 1e-12, f"{value}")
            )
        except Exception as exc:
            results.append(SelfTestCheck("黄金① R²(完美拟合)=1", False, str(exc)))

        # ② 已知残差 → RMSE 精确可算
        try:
            value = rmse([0.0, 0.0, 0.0, 0.0], [1.0, -1.0, 1.0, -1.0])
            results.append(SelfTestCheck("黄金② RMSE=1", abs(value - 1.0) < 1e-12, f"{value}"))
        except Exception as exc:
            results.append(SelfTestCheck("黄金② RMSE=1", False, str(exc)))

        # ③ 完美拟合时 AIC 必须抛错而不是返回 -inf（旧版行为）
        try:
            aic(4, 0.0, 2)
            results.append(SelfTestCheck("黄金③ 完美拟合时 AIC 报错", False, "未抛错（旧版缺陷）"))
        except UndefinedStatisticError as exc:
            results.append(SelfTestCheck("黄金③ 完美拟合时 AIC 报错", True, exc.code))
        except Exception as exc:
            results.append(SelfTestCheck("黄金③ 完美拟合时 AIC 报错", False, str(exc)))

        return results
