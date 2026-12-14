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

**P0（基座）已完成**：应用骨架、三种运行模式、令牌鉴权、统一错误体、
SQLite + Alembic 迁移、31 条预设方程资源化、双语前端骨架、CI 流水线、
PyInstaller 与 NSIS 配置。

**P1（数据层）进行中**，已完成第一个纵向切片：

- DuckDB 连接注册表（同进程同一文件只开一个连接）
- 导入流水线：编码探测（UTF-8 / GB18030 / UTF-16）→ 分隔符按「列数一致性」判定
  → 流式转码（可进度、可取消）→ 落表并生成稳定行标识 `__rid`
- 作业系统：线程池 + SSE 进度 + 协作式取消 + 结构化失败
- 键集分页（`after_rid`）而非 `OFFSET`；`SUMMARIZE` 下推统计
- 前端数据集页：上传 → 进度条 → 列表 → 预览 → 统计 → 删除

**P2（内核基座）已完成**：

- 安全表达式解析器 `kernel/expr/parser.py`：归一化 → `ast.parse` → **白名单**
  校验 → 纯构造 SymPy。**全项目不存在 `eval` / `exec` / `compile`**，
  攻击面在结构上被消除（S-01）。
- `EquationIR` 与类型判定 `kernel/expr/ir.py`：只依据导数结构判断
  algebraic / ode / ode_system / pde，并给出阶数、线性性、自治性。
  31 条预设方程全部分类正确（黄金回归）。
- 代数求值 `kernel/algebra/curve.py` + 定义域诊断：无定义的点以 `nan`
  返回并附原因（`log_domain` / `sqrt_domain` / `div_zero`），不再是一片 NaN。
- 端点 `POST /api/v2/kernel/inspect`、`POST /api/v2/kernel/curve`。
- 内核测试覆盖率 **93%**（目标 ≥90%）。

**P3（ODE 求解器）已完成 ODE 部分**：

- `kernel/ode/system.py`：IR → 一阶方程组（纯代数变形，不掺预设）。
  多阶导数展开、方程归属判定、多分支解拒绝。
- `kernel/ode/solve.py`：刚性判定先于求解（Jacobian 特征值 + |λ|·Δt），
  自动选 RK45 / Radau；不收敛与发散都是结构化错误，不返回半截数据。
- `POST /api/v2/kernel/ode`：返回按分量索引的时间序列。
- **B-01 / B-03 的解级回归已立**（`tests/golden/test_ode_golden.py`）：
  - 增长解必须单调上升且 y(1)≈e（旧版解成 0.37）；
  - 简谐振动一个周期后振幅必须回到 1.0（旧版注入 ζ=0.1 会掉到 0.53）。

**P3（求解器）已完成**：

- ODE：IR → 一阶组、刚性判定先于求解、事件检测（按方向过滤）。
- PDE：一维抛物型 FTCS，**CFL 在推进前校验**，违反即报错并给出建议步长。
- 解级回归：B-01（增长必须单调上升且 y(1)≈e）、B-03（一个周期后振幅回到 1.0）、
  B-05（对流扩散的质心必须按 v·t 平移，配套 v=0 对照组）。

**P4（拟合与统计）已完成**：

- 非线性最小二乘（`kernel/fitting/solve.py`），参数从模型文本自动推断，
  标准误来自协方差矩阵。
- **B-02 / B-06 解级回归**：`SS_tot = 0` 时 R² 返回 `null`、完美拟合时
  AIC/BIC 返回 `null`，原因写进 warnings——拟合本身仍是成功的。
  完美拟合用相对阈值判定：数据经过一次 JSON 往返就会产生 1e-30 的残差，
  只判断 `SSE == 0` 会漏掉这种情况，给出一个「有限但毫无意义」的巨大负数。

**P1 编辑与清洗已完成**：

- 8 种操作：缺失填充（mean/median/zero/ffill/value）、删除缺失行、
  去重、结构化筛选、重命名列、类型转换、异常值（IQR/Z/MAD ×
  flag/drop/clip）、min-max/z-score 归一化。
- 操作串成 CTE 链，**整批要么全生效要么全不生效**；结果先建到临时表，
  失败时现有数据完全不受影响。
- **乐观并发**：ase_version 与当前版本不符时返回 409，两次编辑不会被悄悄叠加。
- 版本链记录每一步的操作 JSON，任何版本都可重放——比重存快照省空间。

P1 剩余：虚拟化滚动表格、清洗操作的前端面板。
P5/P6：分发与前端补全。

### 数据层 API 速查

```
POST   /api/v2/datasets/import          上传并导入（返回 202 + job_id）
GET    /api/v2/datasets                 数据集列表
GET    /api/v2/datasets/{id}            详情
GET    /api/v2/datasets/{id}/columns    列定义
GET    /api/v2/datasets/{id}/rows       行分页（limit + after_rid）
GET    /api/v2/datasets/{id}/stats      描述性统计
DELETE /api/v2/datasets/{id}            删除（同时删掉 DuckDB 文件）

GET    /api/v2/jobs/{id}                作业状态
GET    /api/v2/jobs/{id}/events         SSE 进度流（令牌走查询参数）
POST   /api/v2/jobs/{id}/cancel         请求取消

POST   /api/v2/kernel/inspect           解析方程并返回类型判定（P2）
POST   /api/v2/kernel/curve             y = f(x) 区间求值 + 定义域诊断（P2）
POST   /api/v2/kernel/ode               ODE 初值问题求解 + 事件检测（P3）
POST   /api/v2/kernel/pde               一维抛物型 PDE + CFL 校验（P3）
POST   /api/v2/kernel/fit               最小二乘拟合与统计量（P4）
GET    /api/v2/presets                  预设方程目录（含服务端算好的 LaTeX）

POST   /api/v2/datasets/{id}/edits      应用清洗编辑（乐观并发，409 冲突）
GET    /api/v2/datasets/{id}/versions   版本链
```
