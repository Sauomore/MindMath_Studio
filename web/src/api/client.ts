/**
 * 极薄的 API 客户端。
 *
 * 两个约束来自方案：
 * 1. 令牌从启动 URL 的 `token` 参数读取，并放进 `X-MM-Token`（§8.1）；
 * 2. 错误必须是结构化的 `ErrorBody`，前端按 `code` 查 i18n 文案（§9.5）。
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
    const base = body?.message ?? fallback;
    super(base);
    this.name = "ApiError";
    this.code = code;
    this.traceId = body?.trace_id ?? "-";
    this.hint = body?.hint ?? null;
  }
}

function sessionToken(): string {
  return new URLSearchParams(window.location.search).get("token") ?? "";
}

export async function apiGet<T>(path: string): Promise<T> {
  const token = sessionToken();
  const response = await fetch(path, {
    method: "GET",
    headers: token ? { "X-MM-Token": token } : {},
  });

  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }

  if (!response.ok) {
    throw new ApiError(body as ErrorBody | null, response.statusText);
  }
  return body as T;
}
