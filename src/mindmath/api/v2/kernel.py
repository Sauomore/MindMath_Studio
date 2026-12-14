"""内核端点：方程解析/分类与代数曲线求值（P2）。

这两个端点存在的意义是把内核能力**暴露到可验证的边界上**：不需要打开界面、
不需要跑求解器，就能确认「这条方程被识别成了什么」。
"""

from __future__ import annotations

from fastapi import APIRouter

from mindmath.kernel.algebra.curve import evaluate_curve
from mindmath.kernel.expr.ir import build_ir
from mindmath.kernel.expr.parser import parse_equation
from mindmath.kernel.fitting.solve import FitRequest, fit_model
from mindmath.kernel.ode.solve import OdeRequest, solve_ode
from mindmath.kernel.pde.solve import PdeRequest, solve_pde
from mindmath.schemas.fitting import FitRequestModel, FitResponse, ParameterOut
from mindmath.schemas.kernel import (
    CurveRequest,
    CurveResponse,
    DomainPoint,
    InspectRequest,
    InspectResponse,
)
from mindmath.schemas.ode import EventHitOut, OdeSolveRequest, OdeSolveResponse
from mindmath.schemas.pde import PdeSolveRequest, PdeSolveResponse

router = APIRouter(tags=["kernel"])


@router.post("/kernel/pde", response_model=PdeSolveResponse)
def solve_parabolic_pde(payload: PdeSolveRequest) -> PdeSolveResponse:
    """求解一维抛物型方程（P3）。

    显式格式的稳定性条件在推进之前校验：步长超限时直接报错并给出建议值，
    而不是算出一堆指数放大的噪声再交给用户。
    """
    solution = solve_pde(
        PdeRequest(
            expression=payload.expression,
            x_span=payload.x_span,
            t_span=payload.t_span,
            initial=payload.initial,
            nx=payload.nx,
            dt=payload.dt,
            params=payload.params,
            boundary=payload.boundary,
            snapshots=payload.snapshots,
        )
    )
    return PdeSolveResponse(
        x=solution.x,
        t=solution.t,
        u=solution.u,
        nx=solution.nx,
        nt=solution.nt,
        dx=solution.dx,
        dt=solution.dt,
        method=solution.method,
        cfl=solution.cfl,
        warnings=solution.warnings,
    )


@router.post("/kernel/ode", response_model=OdeSolveResponse)
def solve_initial_value_problem(payload: OdeSolveRequest) -> OdeSolveResponse:
    """求解 ODE 初值问题（P3）。

    对刚性问题的判定在求解之前完成：刚性比过大时自动切到隐式方法，
    并在 ``warnings`` 里说明——而不是让用户在显式方法上等到超时。
    """
    solution = solve_ode(
        OdeRequest(
            expression=payload.expression,
            t_span=payload.t_span,
            y0=payload.y0,
            params=payload.params,
            points=payload.points,
            method=payload.method,
            rtol=payload.rtol,
            atol=payload.atol,
            dependent=payload.dependent,
            independent=payload.independent,
            events=tuple(
                {"expression": event.expression, "direction": event.direction}
                for event in payload.events
            ),
        )
    )
    return OdeSolveResponse(
        independent=solution.independent,
        t=solution.t,
        series=dict(zip(solution.labels, solution.y_components, strict=True)),
        labels=solution.labels,
        order=solution.order,
        method=solution.method_used,
        stiff=solution.stiff,
        stiffness_ratio=solution.stiffness_ratio,
        events=tuple(
            EventHitOut(label=hit.label, time=hit.time, state=hit.state) for hit in solution.events
        ),
        warnings=solution.warnings,
        diagnostics=solution.diagnostics,
    )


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


@router.post("/kernel/fit", response_model=FitResponse)
def fit_curve(payload: FitRequestModel) -> FitResponse:
    """非线性最小二乘拟合（P4）。

    `r2` / `aic` / `bic` 为 `null` 表示该统计量在当前数据上无定义
    （`SS_tot = 0` 或完美拟合），原因写在 `warnings` 里——拟合本身仍是成功的。
    """
    result = fit_model(
        FitRequest(
            model=payload.model,
            x=payload.x,
            y=payload.y,
            params=payload.params,
            p0=payload.p0,
            bounds=payload.bounds,
            sigma=payload.sigma,
            dependent=payload.dependent,
            independent=payload.independent,
        )
    )
    return FitResponse(
        params=tuple(
            ParameterOut(
                name=estimate.name,
                value=estimate.value,
                standard_error=estimate.standard_error,
                lower=estimate.lower,
                upper=estimate.upper,
            )
            for estimate in result.params
        ),
        predictions=result.predictions,
        residuals=result.residuals,
        sse=result.sse,
        rmse=result.rmse,
        r2=result.r2,
        aic=result.aic,
        bic=result.bic,
        n=result.n,
        dof=result.dof,
        iterations=result.iterations,
        converged=result.converged,
        latex=result.latex,
        warnings=result.warnings,
    )
