/** 内核能力的前端封装（P2–P4）。 */

import { apiGet, apiPost } from "./client";

export type EquationKind = "algebraic" | "ode" | "ode_system" | "pde";

export interface InspectResponse {
  kind: EquationKind;
  dependent: string[];
  independent: string[];
  parameters: string[];
  order: number;
  linear: boolean;
  autonomous: boolean;
  latex: string;
  nodes: number;
  warnings: string[];
}

export interface CurveResponse {
  x: number[];
  y: number[];
  latex: string;
  kind: string;
  warnings: string[];
  domain_issues: { position: number; reason: string; expression: string }[];
}

export interface OdeEvent {
  expression: string;
  direction: -1 | 0 | 1;
}

export interface EventHit {
  label: string;
  time: number;
  state: number[];
}

export interface OdeSolveResponse {
  independent: string;
  t: number[];
  series: Record<string, number[]>;
  labels: string[];
  order: number;
  method: string;
  stiff: boolean;
  stiffness_ratio: number;
  events: EventHit[];
  warnings: string[];
  diagnostics: Record<string, number | string>;
}

export interface FitParameter {
  name: string;
  value: number;
  standard_error: number | null;
  lower: number | null;
  upper: number | null;
}

export interface FitResponse {
  params: FitParameter[];
  predictions: number[];
  residuals: number[];
  sse: number;
  rmse: number;
  r2: number | null;
  aic: number | null;
  bic: number | null;
  n: number;
  dof: number;
  iterations: number;
  converged: boolean;
  latex: string;
  warnings: string[];
}

export interface Preset {
  id: string;
  name_zh: string;
  name_en: string;
  category: string;
  expression: string;
  display: string;
  params: string[];
  independent: string[];
  dependent: string[];
  description_zh: string;
  description_en: string;
  expected_kind: string;
  has_golden: boolean;
  latex: string;
}

export function listPresets(): Promise<Preset[]> {
  return apiGet<Preset[]>("/api/v2/presets");
}

export function inspectEquation(payload: {
  expression: string;
  dependent?: string[];
  independent?: string[];
  parameters?: string[];
}): Promise<InspectResponse> {
  return apiPost<InspectResponse>("/api/v2/kernel/inspect", payload);
}

export function evaluateCurve(payload: {
  expression: string;
  x_min?: number;
  x_max?: number;
  steps?: number;
  params?: Record<string, number>;
}): Promise<CurveResponse> {
  return apiPost<CurveResponse>("/api/v2/kernel/curve", payload);
}

export function solveOde(payload: {
  expression: string;
  t_span: [number, number];
  y0: number[];
  params?: Record<string, number>;
  points?: number;
  method?: string;
  dependent?: string[];
  independent?: string[];
  events?: OdeEvent[];
}): Promise<OdeSolveResponse> {
  return apiPost<OdeSolveResponse>("/api/v2/kernel/ode", payload);
}

export function fitModel(payload: {
  model: string;
  x: number[];
  y: number[];
  params?: string[];
  p0?: Record<string, number>;
  bounds?: Record<string, [number | null, number | null]>;
}): Promise<FitResponse> {
  return apiPost<FitResponse>("/api/v2/kernel/fit", payload);
}

/** 把 k/v 形态的参数表解析成数字。空值跳过，非法值报错。 */
export function parseParameters(
  entries: { name: string; value: string }[],
): Record<string, number> {
  const result: Record<string, number> = {};
  for (const entry of entries) {
    if (!entry.name || entry.value.trim() === "") {
      continue;
    }
    const value = Number(entry.value);
    if (!Number.isFinite(value)) {
      throw new Error(`${entry.name} = ${entry.value} 不是有效数字`);
    }
    result[entry.name] = value;
  }
  return result;
}
