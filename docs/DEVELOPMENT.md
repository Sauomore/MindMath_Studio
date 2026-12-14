# 开发指南

本文件对应 **P0（基座期）**。完整技术方案见 `Temp/plan.pdf`（`MMS-ARCH-2026-002`）。

## 环境要求

| 项 | 版本 | 说明 |
|---|---|---|
| Python | 3.11+ | 本项目在 3.11.9 上验证 |
| Node.js | 20+ | 前端构建；本项目在 24.x 上验证 |
| Edge WebView2 | 任意近期版本 | Win11 与近期 Win10 已内置；桌面模式依赖它 |

## 首次搭建

```powershell
cd E:\Mindmath\MindMath_Studio
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
cd web; npm install; npm run build; cd ..
```

## 日常命令

```powershell
# 后端（浏览器模式，自动开浏览器）
.venv\Scripts\python.exe -m mindmath --web --dev

# 前端热更新（Vite，已把 /api 代理到 5000）
cd web; npm run dev

# 桌面窗口模式
.venv\Scripts\python.exe -m mindmath

# 自检（打包冒烟用；--strict 会要求前端产物存在）
.venv\Scripts\python.exe -m mindmath --selftest --strict
```

## 质量门禁（与 CI 一致）

```powershell
.venv\Scripts\python.exe -m ruff format --check .
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m mypy
.venv\Scripts\lint-imports.exe
.venv\Scripts\python.exe -m pytest -q --cov=mindmath
.venv\Scripts\python.exe scripts\check_i18n.py
.venv\Scripts\python.exe scripts\check_offline.py
.venv\Scripts\python.exe scripts\gen_openapi.py --check
```

## 打包

```powershell
.\packaging\build.ps1 -Clean          # 前端构建 + PyInstaller + 自检
.\packaging\build.ps1 -Installer      # 额外生成 NSIS 安装包（需 makensis）
```

产物：`dist\MindMathStudio\MindMathStudio.exe`（one-folder，当前约 45 MB）。

## 几个必须知道的约定

1. **内核不得有 IO**。`src/mindmath/kernel/` 里不许 import `fastapi` / `sqlalchemy` /
   `webview` / `duckdb`，也不许 import 上层的 api / services / data / storage。
   这条由 import-linter 强制，破坏依赖方向会直接让 CI 红。
2. **路径只在 `config.py` 里算**。任何模块需要路径都从 `resource_root()` /
   `web_dist()` / `data_root()` 取，不要自己拼 `sys._MEIPASS`。
3. **前端产物输出到 `src/mindmath/web_dist`**，不是 `web/dist`。这是为了让开发路径与
   PyInstaller 冻结后的路径完全一致。
4. **API 错误必须是 `ErrorBody`**。禁止把 `str(exc)` 塞进响应；`hint` 字段是给人看的
   修正建议，不是可选装饰。
5. **文案不进后端**。后端只返回 `code` + 结构化 `detail`，界面文案在前端的
   `web/src/i18n/locales/` 中维护。

## 目录速览

```
src/mindmath/
├─ __main__.py        三种运行模式入口
├─ config.py          路径与配置（路径解析的唯一处所）
├─ errors.py          跨层异常基类
├─ server.py          uvicorn 启动 / 就绪探测 / 关闭
├─ api/               薄路由层（app 工厂、中间件、错误映射、v2 端点）
├─ schemas/           Pydantic 契约
├─ services/          编排层（目前只有 diagnostics）
├─ kernel/            纯函数领域内核（metrics 已实现，其余为 P1–P4 占位）
├─ storage/           SQLite + Alembic 迁移
├─ data/ worker/ scripts_gen/   后续分期的占位
└─ desktop/           pywebview 外壳与单实例锁

web/                  React + TS + Vite 前端
tests/                unit / integration
packaging/            PyInstaller spec、NSIS、构建脚本
scripts/              校验与生成脚本
```

## 当前进度

P0 已完成：应用骨架、三种运行模式、令牌鉴权、统一错误体、SQLite + 迁移、
31 条预设方程资源化、双语前端骨架、CI 流水线、PyInstaller 与 NSIS 配置。

P1 起按方案 §12 推进。
