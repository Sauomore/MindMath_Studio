"""内核端点：方程解析/分类与代数曲线求值（P2）。

这两个端点存在的意义是把内核能力**暴露到可验证的边界上**：不需要打开界面、
不需要跑求解器，就能确认「这条方程被识别成了什么」。
"""

from __future__ import annotations

from fastapi import APIRouter

from mindmath.kernel.algebra.curve import evaluate_curve
from mindmath.kernel.expr.ir import build_ir
from mindmath.kernel.expr.parser import parse_equation
from mindmath.schemas.kernel import (
    CurveRequest,
    CurveResponse,
    DomainPoint,
    InspectRequest,
    InspectResponse,
)

router = APIRouter(tags=["kernel"])


@router.post("/kernel/inspect", response_model=InspectResponse)
def inspect_equation(payload: InspectRequest) -> InspectResponse:
    """解析方程并返回结构化类型判定。

    判定只看导数结构，与方程名字、描述文字无关——这正是 v1.1 靠
    ``"d2y" in eq_str`` 分发导致 B-01～B-05 的根因。
    """
    parsed = parse_equation(
        payload.expression,
        dependent=payload.dependent,
        independent=payload.independent,
        parameters=payload.parameters,
        derived=payload.derived,
    )
    ir = build_ir(parsed, raw=payload.expression)
    return InspectResponse(
        kind=ir.kind,
        dependent=ir.dependent,
        independent=ir.independent,
        parameters=ir.parameters,
        order=ir.order,
        linear=ir.linear,
        autonomous=ir.autonomous,
        latex=ir.latex,
        nodes=ir.nodes,
        warnings=ir.warnings,
    )


@router.post("/kernel/curve", response_model=CurveResponse)
def evaluate_expression(payload: CurveRequest) -> CurveResponse:
    """把 ``y = f(x)`` 在 ``[x_min, x_max]`` 上求值。

    无定义的点以 ``nan`` 返回，同时在 ``domain_issues`` 里给出**原因**，
    而不是让用户面对一片 NaN（§6.4）。
    """
    curve = evaluate_curve(
        payload.expression,
        x_min=payload.x_min,
        x_max=payload.x_max,
        steps=payload.steps,
        params=payload.params,
        dependent=payload.dependent,
        independent=payload.independent,
        derived=payload.derived,
    )
    return CurveResponse(
        x=curve.x,
        y=curve.y,
        latex=curve.latex,
        kind=curve.kind,
        warnings=curve.warnings,
        domain_issues=tuple(
            DomainPoint(position=issue.position, reason=issue.reason, expression=issue.expression)
            for issue in curve.issues
        ),
    )
