"""后台作业线程池（P1 实现）。

长任务（导入、求解、ML 训练、不确定性分析）必须离开 HTTP 请求线程，
并通过 SSE 向前端推送进度（§8.5）。
"""

from __future__ import annotations

__all__: list[str] = []
