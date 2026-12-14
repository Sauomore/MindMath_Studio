import { useCallback, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "../api/client";
import {
  applyEdits,
  type ColumnInfo,
  type DatasetVersion,
  type EditOperation,
  type EditResult,
} from "../api/datasets";

type OpKind = EditOperation["op"];

const OP_ORDER: OpKind[] = [
  "fill_missing",
  "drop_missing",
  "drop_duplicates",
  "filter",
  "rename_column",
  "cast_column",
  "outliers",
  "normalize",
];

const CAST_TARGETS = [
  "double",
  "float",
  "bigint",
  "integer",
  "varchar",
  "text",
  "boolean",
  "date",
  "timestamp",
] as const;

interface CleaningPanelProps {
  datasetId: string;
  version: number;
  columns: ColumnInfo[];
  onApplied: (result: EditResult) => void;
  versions: DatasetVersion[];
  onReloadVersions: () => void;
}

/** 当前正在编辑的那一条操作的表单状态。 */
interface Draft {
  kind: OpKind;
  column: string;
  columns: string[];
  strategy: "mean" | "median" | "zero" | "ffill" | "value";
  value: string;
  operator: ">" | ">=" | "<" | "<=" | "==" | "!=" | "is_null" | "not_null";
  mode: "keep" | "drop";
  how: "any" | "all";
  newName: string;
  target: (typeof CAST_TARGETS)[number];
  method: "iqr" | "zscore" | "mad";
  normalizeMethod: "minmax" | "zscore";
  action: "flag" | "drop" | "clip";
  factor: string;
}

const EMPTY_DRAFT: Draft = {
  kind: "fill_missing",
  column: "",
  columns: [],
  strategy: "mean",
  value: "",
  operator: ">",
  mode: "keep",
  how: "any",
  newName: "",
  target: "double",
  method: "iqr",
  normalizeMethod: "minmax",
  action: "flag",
  factor: "1.5",
};

type Translate = (key: string, options: Record<string, unknown>) => string;

function describe(operation: EditOperation, t: Translate): string {
  switch (operation.op) {
    case "fill_missing":
      return t("cleaning.desc.fill", { column: operation.column, strategy: operation.strategy });
    case "drop_missing":
      return t("cleaning.desc.dropMissing", { how: operation.how, count: operation.columns.length });
    case "drop_duplicates":
      return t("cleaning.desc.duplicates", { count: operation.columns.length });
    case "filter":
      return t("cleaning.desc.filter", { column: operation.column, operator: operation.operator, mode: operation.mode });
    case "rename_column":
      return t("cleaning.desc.rename", { column: operation.column, next: operation.new_name });
    case "cast_column":
      return t("cleaning.desc.cast", { column: operation.column, target: operation.target });
    case "outliers":
      return t("cleaning.desc.outliers", { method: operation.method, action: operation.action, factor: operation.factor });
    default:
      return t("cleaning.desc.normalize", { column: operation.column, method: operation.method });
  }
}

export function CleaningPanel({
  datasetId,
  version,
  columns,
  onApplied,
  versions,
  onReloadVersions,
}: CleaningPanelProps) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  const [pending, setPending] = useState<EditOperation[]>([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [conflict, setConflict] = useState(false);
  const [busy, setBusy] = useState(false);

  const editable = columns.filter((column) => !column.hidden);
  const names = editable.map((column) => column.name);

  const buildOperation = useCallback((): EditOperation => {
    const value = draft.value.trim() === "" ? null : Number.isNaN(Number(draft.value)) ? draft.value : Number(draft.value);
    switch (draft.kind) {
      case "fill_missing": {
        const operation: EditOperation = {
          op: "fill_missing",
          column: draft.column || names[0] || "",
          strategy: draft.strategy,
        };
        if (draft.strategy === "value") {
          operation.value = value;
        }
        return operation;
      }
      case "drop_missing":
        return { op: "drop_missing", columns: draft.columns, how: draft.how };
      case "drop_duplicates":
        return { op: "drop_duplicates", columns: draft.columns };
      case "filter":
        return {
          op: "filter",
          column: draft.column || names[0] || "",
          operator: draft.operator,
          value,
          mode: draft.mode,
        };
      case "rename_column":
        return { op: "rename_column", column: draft.column || names[0] || "", new_name: draft.newName };
      case "cast_column":
        return { op: "cast_column", column: draft.column || names[0] || "", target: draft.target };
      case "outliers":
        return {
          op: "outliers",
          columns: draft.columns,
          method: draft.method,
          action: draft.action,
          factor: Number(draft.factor) || 1.5,
        };
      default:
        return {
          op: "normalize",
          column: draft.column || names[0] || "",
          method: draft.normalizeMethod,
        };
    }
  }, [draft, names]);

  const addPending = useCallback(() => {
    setError(null);
    try {
      const operation = buildOperation();
      if (operation.op === "rename_column" && !operation.new_name.trim()) {
        throw new Error(t("cleaning.needNewName"));
      }
      setPending((current) => [...current, operation]);
      setDraft((current) => ({ ...current, newName: "", value: "" }));
    } catch (cause) {
      setError(cause instanceof ApiError ? cause : new ApiError(null, String(cause)));
    }
  }, [buildOperation, t]);

  const apply = useCallback(async () => {
    if (pending.length === 0) {
      return;
    }
    setBusy(true);
    setError(null);
    setConflict(false);
    try {
      const result = await applyEdits(datasetId, version, pending, message);
      setPending([]);
      setMessage("");
      onApplied(result);
      onReloadVersions();
    } catch (cause) {
      const apiError = cause instanceof ApiError ? cause : new ApiError(null, String(cause));
      setConflict(apiError.code === "CONFLICT");
      setError(apiError);
    } finally {
      setBusy(false);
    }
  }, [datasetId, message, onApplied, onReloadVersions, pending, version]);

  const toggleColumn = (name: string) => {
    setDraft((current) => ({
      ...current,
      columns: current.columns.includes(name)
        ? current.columns.filter((item) => item !== name)
        : [...current.columns, name],
    }));
  };

  const usesMultiColumns = draft.kind === "drop_missing" || draft.kind === "drop_duplicates" || draft.kind === "outliers";
  const usesSingleColumn =
    draft.kind === "fill_missing" || draft.kind === "filter" || draft.kind === "rename_column" ||
    draft.kind === "cast_column" || draft.kind === "normalize";

  return (
    <section className="card card--plain">
      <header className="card__head">
        <div>
          <h2>{t("cleaning.title")}</h2>
          <p className="card__sub">{t("cleaning.subtitle", { version })}</p>
        </div>
        <span className="badge">{t("cleaning.pendingCount", { count: pending.length })}</span>
      </header>

      <div className="field-row">
        <label className="field">
          <span>{t("cleaning.operation")}</span>
          <select
            id="cleaning-op"
            value={draft.kind}
            onChange={(event) => setDraft({ ...EMPTY_DRAFT, kind: event.target.value as OpKind, column: names[0] ?? "" })}
          >
            {OP_ORDER.map((kind) => (
              <option key={kind} value={kind}>
                {t(`cleaning.op.${kind}`)}
              </option>
            ))}
          </select>
        </label>

        {usesSingleColumn && (
          <label className="field">
            <span>{t("cleaning.column")}</span>
            <select value={draft.column || names[0] || ""} onChange={(event) => setDraft({ ...draft, column: event.target.value })}>
              {names.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </label>
        )}

        {draft.kind === "fill_missing" && (
          <>
            <label className="field field--narrow">
              <span>{t("cleaning.strategy")}</span>
              <select
                value={draft.strategy}
                onChange={(event) => setDraft({ ...draft, strategy: event.target.value as Draft["strategy"] })}
              >
                {(["mean", "median", "zero", "ffill", "value"] as const).map((item) => (
                  <option key={item} value={item}>
                    {t(`cleaning.strategy.${item}`)}
                  </option>
                ))}
              </select>
            </label>
            {draft.strategy === "value" && (
              <label className="field field--narrow">
                <span>{t("cleaning.value")}</span>
                <input value={draft.value} onChange={(event) => setDraft({ ...draft, value: event.target.value })} />
              </label>
            )}
          </>
        )}

        {(draft.kind === "drop_missing") && (
          <label className="field field--narrow">
            <span>{t("cleaning.how")}</span>
            <select value={draft.how} onChange={(event) => setDraft({ ...draft, how: event.target.value as "any" | "all" })}>
              <option value="any">{t("cleaning.howAny")}</option>
              <option value="all">{t("cleaning.howAll")}</option>
            </select>
          </label>
        )}

        {draft.kind === "filter" && (
          <>
            <label className="field field--narrow">
              <span>{t("cleaning.operator")}</span>
              <select
                value={draft.operator}
                onChange={(event) => setDraft({ ...draft, operator: event.target.value as Draft["operator"] })}
              >
                {[">", ">=", "<", "<=", "==", "!=", "is_null", "not_null"].map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </select>
            </label>
            {draft.operator !== "is_null" && draft.operator !== "not_null" && (
              <label className="field field--narrow">
                <span>{t("cleaning.value")}</span>
                <input value={draft.value} onChange={(event) => setDraft({ ...draft, value: event.target.value })} />
              </label>
            )}
            <label className="field field--narrow">
              <span>{t("cleaning.mode")}</span>
              <select value={draft.mode} onChange={(event) => setDraft({ ...draft, mode: event.target.value as "keep" | "drop" })}>
                <option value="keep">{t("cleaning.modeKeep")}</option>
                <option value="drop">{t("cleaning.modeDrop")}</option>
              </select>
            </label>
          </>
        )}

        {draft.kind === "rename_column" && (
          <label className="field">
            <span>{t("cleaning.newName")}</span>
            <input value={draft.newName} onChange={(event) => setDraft({ ...draft, newName: event.target.value })} />
          </label>
        )}

        {draft.kind === "cast_column" && (
          <label className="field field--narrow">
            <span>{t("cleaning.target")}</span>
            <select
              value={draft.target}
              onChange={(event) => setDraft({ ...draft, target: event.target.value as Draft["target"] })}
            >
              {CAST_TARGETS.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>
        )}

        {draft.kind === "outliers" && (
          <>
            <label className="field field--narrow">
              <span>{t("cleaning.method")}</span>
              <select
                value={draft.method}
                onChange={(event) => setDraft({ ...draft, method: event.target.value as Draft["method"] })}
              >
                {(["iqr", "zscore", "mad"] as const).map((item) => (
                  <option key={item} value={item}>
                    {item.toUpperCase()}
                  </option>
                ))}
              </select>
            </label>
            <label className="field field--narrow">
              <span>{t("cleaning.action")}</span>
              <select
                value={draft.action}
                onChange={(event) => setDraft({ ...draft, action: event.target.value as Draft["action"] })}
              >
                {(["flag", "drop", "clip"] as const).map((item) => (
                  <option key={item} value={item}>
                    {t(`cleaning.action.${item}`)}
                  </option>
                ))}
              </select>
            </label>
            <label className="field field--narrow">
              <span>{t("cleaning.factor")}</span>
              <input value={draft.factor} onChange={(event) => setDraft({ ...draft, factor: event.target.value })} />
            </label>
          </>
        )}

        {draft.kind === "normalize" && (
          <label className="field field--narrow">
            <span>{t("cleaning.method")}</span>
            <select
              value={draft.normalizeMethod}
              onChange={(event) => setDraft({ ...draft, normalizeMethod: event.target.value as "minmax" | "zscore" })}
            >
              <option value="minmax">min-max</option>
              <option value="zscore">z-score</option>
            </select>
          </label>
        )}

        <button type="button" id="cleaning-add" className="btn" onClick={addPending}>
          {t("cleaning.add")}
        </button>
      </div>

      {usesMultiColumns && (
        <div className="chip-row">
          <span className="muted">{t("cleaning.multiHint")}</span>
          {names.map((name) => (
            <button
              key={name}
              type="button"
              className={`chip${draft.columns.includes(name) ? " is-active" : ""}`}
              onClick={() => toggleColumn(name)}
            >
              {name}
            </button>
          ))}
        </div>
      )}

      {error && (
        <div className={conflict ? "alert" : "alert alert--warn"} role="alert">
          <strong>{conflict ? t("cleaning.conflictTitle") : t("cleaning.errorTitle")}</strong>
          <code>{error.code}</code>
          <span>{error.message}</span>
          {conflict && <span className="muted">{t("cleaning.conflictHint")}</span>}
        </div>
      )}

      {pending.length > 0 && (
        <ol className="change-list">
          {pending.map((operation, index) => (
            <li key={`${operation.op}-${index}`}>
              <span className="change-list__index">{index + 1}</span>
              <span>{describe(operation, t as unknown as Translate)}</span>
              <button
                type="button"
                className="btn btn--danger"
                onClick={() => setPending((current) => current.filter((_, position) => position !== index))}
              >
                {t("cleaning.remove")}
              </button>
            </li>
          ))}
        </ol>
      )}

      <div className="field-row">
        <label className="field field--wide">
          <span>{t("cleaning.message")}</span>
          <input value={message} onChange={(event) => setMessage(event.target.value)} placeholder={t("cleaning.messageHint")} />
        </label>
        <button
          type="button"
          id="cleaning-apply"
          className="btn btn--primary"
          onClick={() => void apply()}
          disabled={busy || pending.length === 0}
        >
          {busy ? t("cleaning.applying") : t("cleaning.apply", { count: pending.length })}
        </button>
      </div>

      {versions.length > 0 && (
        <details className="stats">
          <summary>{t("cleaning.history")}</summary>
          <div className="table-scroll table-scroll--x">
            <table className="grid-table grid-table--dense">
              <thead>
                <tr>
                  <th className="is-num">{t("cleaning.version")}</th>
                  <th>{t("cleaning.kind")}</th>
                  <th>{t("cleaning.summary")}</th>
                  <th className="is-num">{t("cleaning.rows")}</th>
                  <th className="is-num">{t("cleaning.columns")}</th>
                </tr>
              </thead>
              <tbody>
                {versions.map((item) => (
                  <tr key={item.version}>
                    <td className="is-num">v{item.version}</td>
                    <td className="mono">{item.kind}</td>
                    <td>{item.summary || "—"}</td>
                    <td className="is-num">{item.row_count}</td>
                    <td className="is-num">{item.column_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </section>
  );
}
