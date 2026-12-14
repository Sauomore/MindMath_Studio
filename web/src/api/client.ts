/**
 * 极薄的 API 客户端。
 *
 * 三个约束来自方案：
 * 1. 令牌从启动 URL 的 `token` 参数读取，并放进 `X-MM-Token`（§8.1）；
 * 2. 错误必须是结构化的 `ErrorBody`，前端按 `code` 查 i18n 文案（§9.5）；
 * 3. 作业进度走 SSE，`EventSource` 无法设置请求头，故令牌走查询参数。
 */

export interface ErrorBody {
  code: string;
  message: string;
  field?: string | null;
  detail?: Record<string, unknown>;
  hint?: string | null;
  trace_id: string;
}

export class ApiError extends Error {
  readonly code: string;
  readonly traceId: string;
  readonly hint?: string | null;

  constructor(body: ErrorBody | null, fallback: string) {
    const code = body?.code ?? "NETWORK_ERROR";
    super(body?.message ?? fallback);
    this.name = "ApiError";
    this.code = code;
    this.traceId = body?.trace_id ?? "-";
    this.hint = body?.hint ?? null;
  }
}

export function sessionToken(): string {
  return new URLSearchParams(window.location.search).get("token") ?? "";
}

function headers(extra?: Record<string, string>): Record<string, string> {
  const token = sessionToken();
  return { ...(token ? { "X-MM-Token": token } : {}), ...extra };
}

async function parse(response: Response): Promise<unknown> {
  if (response.status === 204) {
    return null;
  }
  const text = await response.text();
  if (!text) {
    return null;
  }
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

async function request(
  path: string,
  init: RequestInit,
): Promise<unknown> {
  const response = await fetch(path, init);
  const body = await parse(response);
  if (!response.ok) {
    throw new ApiError(body as ErrorBody | null, response.statusText);
  }
  return body;
}

export async function apiGet<T>(path: string): Promise<T> {
  return (await request(path, { method: "GET", headers: headers() })) as T;
}

export async function apiPost<T>(path: string, body?: unknown): Promise<T> {
  const init: RequestInit = {
    method: "POST",
    headers: headers({ "Content-Type": "application/json" }),
  };
  // exactOptionalPropertyTypes 下不能显式传 body: undefined
  if (body !== undefined) {
    init.body = JSON.stringify(body);
  }
  return (await request(path, init)) as T;
}

export async function apiDelete(path: string): Promise<void> {
  await request(path, { method: "DELETE", headers: headers() });
}

export async function apiUpload<T>(path: string, file: File): Promise<T> {
  const form = new FormData();
  form.append("file", file, file.name);
  // 不要手工设置 Content-Type：浏览器需要自己补 multipart boundary
  return (await request(path, { method: "POST", headers: headers(), body: form })) as T;
}

/** 作业事件流的 URL（令牌走查询参数，因为 EventSource 不能带请求头）。 */
export function jobEventUrl(jobId: string): string {
  const token = sessionToken();
  const query = token ? `?token=${encodeURIComponent(token)}` : "";
  return `/api/v2/jobs/${encodeURIComponent(jobId)}/events${query}`;
}
