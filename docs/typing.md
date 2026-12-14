# 类型检查策略

本项目的 `mypy` 配置采用**分层 strict**（方案 §11.4）。这里说明为什么这样分，
以及新增 `# type: ignore` 时必须遵守的规则。

## 为什么不是全量 strict

要求「全量 strict」在一个重度使用 pandas / numpy / scipy 的项目上不可行：
这些库的类型存根覆盖不完整，strict 会产生大量无法在当前版本修复的噪声，
最终只能靠大面积 `# type: ignore` 掩盖——那比不做更糟，因为它制造了「已经类型安全」的假象。

因此：

- **strict**：`kernel/`、`schemas/`、`services/` —— 这些是我们自己写的纯逻辑，类型价值最高；
- **基础模式**：`api/`、`data/`、`storage/`、`desktop/` —— 第三方边界噪声大；
- **判据**：`kernel/` 中**不允许**出现任何 `# type: ignore`。出现即说明 Protocol 隔离不彻底。

## pandas / numpy 边界的隔离

内核不认识 `DataFrame`，只认识下面的 Protocol：

```python
class NumericSeries(Protocol):
    def to_numpy(self) -> npt.NDArray[np.float64]: ...
```

pandas 的具体形状被限制在 `data/` 与 `services/` 的少数适配函数里。这样 strict
才可能真正通过，而不是靠忽略。

## `ignore_missing_imports` 白名单

下列第三方包目前没有可用的类型存根，因此允许 `ignore_missing_imports`。
**新增条目必须在此登记并写明原因。**

| 包 | 原因 |
|---|---|
| `duckdb` | P1 引入；随包提供的桩不完整 |
| `webview` | pywebview 无官方存根 |
| `pythonnet` / `clr_loader` | 动态加载 .NET，无静态类型可循 |

> 注：`alembic`、`sqlalchemy`、`pydantic`、`fastapi` 都有可用的类型信息，**不在白名单内**。

## `# type: ignore` 规则

1. 必须写成 `# type: ignore[<error-code>]`，禁止裸 `# type: ignore`（`warn_unused_ignores`
   与错误码一起保证它只忽略确实需要忽略的那一条）；
2. 必须在同一行或上一行写明原因；
3. 集中在 `api/`（FastAPI 装饰器与 `Depends` 的泛型噪声）与 `storage/`（SQLAlchemy 事件回调）
   两处，其它位置出现需要评审；
4. 新增 ignore 时，若 `count(# type: ignore)` 上升，PR 描述里必须说明理由。

## 检查命令

```powershell
.venv\Scripts\python.exe -m mypy                              # 按 pyproject 的分层配置
.venv\Scripts\python.exe -m mypy --strict src\mindmath\kernel  # 内核单独过一遍 strict
```

第二条命令应当永远输出 `Success`。它若报错，说明内核被写脏了。
