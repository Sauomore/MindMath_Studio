/** 与后端 Pydantic 契约对应的类型（P0 期手工维护；P1 起由 OpenAPI 生成）。 */

export interface HealthResponse {
  status: "ok";
  version: string;
  mode: string;
  data_root: string;
  db_schema: number;
  web_dist: boolean;
  preset_equations: number;
  uptime_s: number;
}
