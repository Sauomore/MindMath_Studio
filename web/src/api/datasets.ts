/** 数据集 API 的类型化封装（与后端 schemas/dataset.py 对应）。 */

import { apiDelete, apiGet, apiPost, apiUpload } from "./client";

export interface DatasetSummary {
  id: string;
  name: string;
  original_filename: string;
  size_bytes: number;
  row_count: number;
  column_count: number;
  encoding: string;
  delimiter: string;
  version: number;
  status: string;
  warnings: string[];
  created_at: string | null;
}

export interface ColumnInfo {
  name: string;
  type: string;
  hidden: boolean;
}

export type Cell = string | number | boolean | null;

export interface RowsPage {
  rows: Array<Record<string, Cell>>;
  columns: ColumnInfo[];
  next_after_rid: number | null;
  total_rows: number;
  version: number;
}

export interface ColumnStatistics {
  name: string;
  type: string;
  count: number | null;
  null_percentage: number | null;
  minimum: number | string | null;
  maximum: number | string | null;
  approx_unique: number | null;
  average: number | null;
  stddev: number | null;
  q25: number | null;
  q50: number | null;
  q75: number | null;
}

export interface DatasetStats {
  dataset_id: string;
  row_count: number;
  columns: ColumnStatistics[];
}

export interface ImportAccepted {
  job_id: string;
  kind: string;
}

export type JobState = "queued" | "running" | "succeeded" | "failed" | "cancelled";

export interface JobStatus {
  job_id: string;
  kind: string;
  state: JobState;
  progress: number;
  message: string;
  elapsed_s: number | null;
  result: Record<string, unknown> | null;
  error: { code: string; message: string; hint?: string | null } | null;
}

export function listDatasets(): Promise<DatasetSummary[]> {
  return apiGet<DatasetSummary[]>("/api/v2/datasets");
}

export function importDataset(file: File): Promise<ImportAccepted> {
  return apiUpload<ImportAccepted>("/api/v2/datasets/import", file);
}

export function deleteDataset(id: string): Promise<void> {
  return apiDelete(`/api/v2/datasets/${encodeURIComponent(id)}`);
}

export function getRows(
  id: string,
  options: { limit?: number; afterRid?: number | null } = {},
): Promise<RowsPage> {
  const params = new URLSearchParams();
  params.set("limit", String(options.limit ?? 100));
  if (options.afterRid !== null && options.afterRid !== undefined) {
    params.set("after_rid", String(options.afterRid));
  }
  return apiGet<RowsPage>(`/api/v2/datasets/${encodeURIComponent(id)}/rows?${params.toString()}`);
}

export function getStats(id: string): Promise<DatasetStats> {
  return apiGet<DatasetStats>(`/api/v2/datasets/${encodeURIComponent(id)}/stats`);
}

/** 未换算单位的人读体积。 */
export function formatBytes(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  const units = ["KB", "MB", "GB", "TB"];
  let value = bytes / 1024;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  return `${value.toFixed(value < 10 ? 1 : 0)} ${units[index]}`;
}

/** 单元格显示：null 用破折号，浮点截断到 6 位有效数字。 */
export function formatCell(value: Cell): string {
  if (value === null || value === undefined) {
    return "—";
  }
  if (typeof value === "number") {
    if (Number.isInteger(value)) {
      return String(value);
    }
    return String(Number(value.toPrecision(6)));
  }
  if (typeof value === "boolean") {
    return value ? "true" : "false";
  }
  return value;
}

// ── 清洗编辑（P1-b）───────────────────────────────────────────
export type EditOperation =
  | { op: "fill_missing"; column: string; strategy: "mean" | "median" | "zero" | "ffill" | "value"; value?: number | string | null }
  | { op: "drop_missing"; columns: string[]; how: "any" | "all" }
  | { op: "drop_duplicates"; columns: string[] }
  | {
      op: "filter";
      column: string;
      operator: ">" | ">=" | "<" | "<=" | "==" | "!=" | "is_null" | "not_null";
      value?: number | string | null;
      mode: "keep" | "drop";
    }
  | { op: "rename_column"; column: string; new_name: string }
  | { op: "cast_column"; column: string; target: "double" | "float" | "bigint" | "integer" | "varchar" | "text" | "boolean" | "date" | "timestamp" }
  | { op: "outliers"; columns: string[]; method: "iqr" | "zscore" | "mad"; action: "flag" | "drop" | "clip"; factor: number }
  | { op: "normalize"; column: string; method: "minmax" | "zscore" };

export interface EditResult {
  dataset_id: string;
  version: number;
  row_count: number;
  column_count: number;
  rows_before: number;
  columns_before: number;
  summaries: string[];
  warnings: string[];
}

export interface DatasetVersion {
  version: number;
  kind: string;
  summary: string;
  row_count: number;
  column_count: number;
  created_at: string | null;
}

export function applyEdits(
  id: string,
  baseVersion: number,
  operations: EditOperation[],
  message = "",
): Promise<EditResult> {
  return apiPost<EditResult>(`/api/v2/datasets/${encodeURIComponent(id)}/edits`, {
    base_version: baseVersion,
    operations,
    message,
  });
}

export function listVersions(id: string): Promise<DatasetVersion[]> {
  return apiGet<DatasetVersion[]>(`/api/v2/datasets/${encodeURIComponent(id)}/versions`);
}
