import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, jobEventUrl } from "../api/client";
import { CleaningPanel } from "../components/CleaningPanel";
import {
  deleteDataset,
  listVersions,
  formatBytes,
  formatCell,
  getRows,
  getStats,
  importDataset,
  listDatasets,
  type DatasetStats,
  type DatasetSummary,
  type DatasetVersion,
  type JobStatus,
  type RowsPage,
} from "../api/datasets";

interface UploadState {
  progress: number;
  message: string;
}

const PAGE_SIZE = 100;

/**
 * 订阅作业事件流。
 *
 * SSE 断开时降级为一次性查询：宁可丢进度，也不能让界面卡在「导入中」不动。
 */
function watchJob(
  jobId: string,
  onUpdate: (job: JobStatus) => void,
  onFinished: (job: JobStatus) => void,
): () => void {
  const source = new EventSource(jobEventUrl(jobId));
  const parse = (event: MessageEvent<string>): JobStatus => JSON.parse(event.data) as JobStatus;

  const progress = (event: MessageEvent<string>) => onUpdate(parse(event));
  const done = (event: MessageEvent<string>) => {
    source.close();
    onFinished(parse(event));
  };
  source.addEventListener("progress", progress as EventListener);
  source.addEventListener("done", done as EventListener);
  source.onerror = () => {
    source.close();
    void fetch(`/api/v2/jobs/${jobId}?token=${encodeURIComponent(
      new URLSearchParams(window.location.search).get("token") ?? "",
    )}`)
      .then((response) => response.json())
      .then((job: JobStatus) => onFinished(job))
      .catch(() => onFinished({
        job_id: jobId,
        kind: "import",
        state: "failed",
        progress: 0,
        message: "连接中断",
        elapsed_s: null,
        result: null,
        error: { code: "STREAM_LOST", message: "作业进度流中断，请刷新后确认结果。" },
      }));
  };

  return () => source.close();
}

export function Datasets() {
  const { t } = useTranslation();
  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [page, setPage] = useState<RowsPage | null>(null);
  const [stats, setStats] = useState<DatasetStats | null>(null);
  const [versions, setVersions] = useState<DatasetVersion[]>([]);
  const [upload, setUpload] = useState<UploadState | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);

  const fileInput = useRef<HTMLInputElement>(null);
  const unsubscribe = useRef<(() => void) | null>(null);

  useEffect(() => () => unsubscribe.current?.(), []);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      setDatasets(await listDatasets());
      setError(null);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause : new ApiError(null, String(cause)));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const openDataset = useCallback(async (id: string) => {
    setSelectedId(id);
    setPage(null);
    setStats(null);
    try {
      const [rows, statistics, history] = await Promise.all([
        getRows(id, { limit: PAGE_SIZE }),
        getStats(id),
        listVersions(id),
      ]);
      setPage(rows);
      setStats(statistics);
      setVersions(history);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause : new ApiError(null, String(cause)));
    }
  }, []);

  const loadMore = useCallback(async () => {
    if (!selectedId || !page?.next_after_rid) {
      return;
    }
    try {
      const next = await getRows(selectedId, {
        limit: PAGE_SIZE,
        afterRid: page.next_after_rid,
      });
      setPage({ ...next, rows: [...page.rows, ...next.rows] });
    } catch (cause) {
      setError(cause instanceof ApiError ? cause : new ApiError(null, String(cause)));
    }
  }, [page, selectedId]);

  const handleFile = useCallback(
    async (file: File) => {
      setError(null);
      setUpload({ progress: 0, message: t("data.uploading") });
      try {
        const accepted = await importDataset(file);
        unsubscribe.current?.();
        unsubscribe.current = watchJob(
          accepted.job_id,
          (job) => setUpload({ progress: job.progress, message: job.message }),
          (job) => {
            unsubscribe.current = null;
            setUpload(null);
            if (job.state === "succeeded") {
              void refresh();
            } else {
              setError(
                new ApiError(
                  {
                    code: job.error?.code ?? "IMPORT_FAILED",
                    message: job.error?.message ?? "导入失败",
                    hint: job.error?.hint ?? null,
                    trace_id: job.job_id,
                  },
                  "导入失败",
                ),
              );
            }
          },
        );
      } catch (cause) {
        setUpload(null);
        setError(cause instanceof ApiError ? cause : new ApiError(null, String(cause)));
      }
    },
    [refresh, t],
  );

  const handleDelete = useCallback(
    async (id: string) => {
      if (!window.confirm(t("data.confirmDelete"))) {
        return;
      }
      try {
        await deleteDataset(id);
        if (selectedId === id) {
          setSelectedId(null);
          setPage(null);
          setStats(null);
        }
        await refresh();
      } catch (cause) {
        setError(cause instanceof ApiError ? cause : new ApiError(null, String(cause)));
      }
    },
    [refresh, selectedId, t],
  );

  const visibleColumns = page?.columns.filter((column) => !column.hidden) ?? [];

  return (
    <div className="stack">
      <section className="card">
        <header className="card__head">
          <div>
            <h2>{t("data.title")}</h2>
            <p className="card__sub">{t("data.subtitle")}</p>
          </div>
          <div className="toolbar">
            <button type="button" className="btn" onClick={() => void refresh()} disabled={loading}>
              {t("status.refresh")}
            </button>
            <button
              type="button"
              className="btn btn--primary"
              onClick={() => fileInput.current?.click()}
              disabled={upload !== null}
            >
              {t("data.import")}
            </button>
            <input
              ref={fileInput}
              type="file"
              accept=".csv,.tsv,.txt"
              hidden
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (file) {
                  void handleFile(file);
                }
              }}
            />
          </div>
        </header>

        {upload && (
          <div className="progress" role="status" aria-live="polite">
            <div className="progress__bar" style={{ width: `${Math.round(upload.progress * 100)}%` }} />
            <span className="progress__label">
              {upload.message || t("data.uploading")} · {Math.round(upload.progress * 100)}%
            </span>
          </div>
        )}

        {error && (
          <div className="alert" role="alert">
            <strong>{t("data.errorTitle")}</strong>
            <code>{error.code}</code>
            <span>{error.message}</span>
            {error.hint && <span className="muted">{error.hint}</span>}
          </div>
        )}

        {loading && <p className="muted">{t("status.loading")}</p>}

        {!loading && datasets.length === 0 && !upload && (
          <p className="empty">{t("data.empty")}</p>
        )}

        {datasets.length > 0 && (
          <div className="table-scroll table-scroll--x">
            <table className="grid-table">
              <thead>
              <tr>
                <th>{t("data.col.name")}</th>
                <th className="is-num">{t("data.col.rows")}</th>
                <th className="is-num">{t("data.col.columns")}</th>
                <th>{t("data.col.encoding")}</th>
                <th className="is-num">{t("data.col.size")}</th>
                <th>{t("data.col.created")}</th>
                <th aria-label={t("data.col.actions")} />
              </tr>
              </thead>
              <tbody>
                {datasets.map((dataset) => (
                <tr
                  key={dataset.id}
                  className={dataset.id === selectedId ? "is-selected" : undefined}
                >
                  <td>
                    <button
                      type="button"
                      className="link"
                      onClick={() => void openDataset(dataset.id)}
                    >
                      {dataset.name}
                    </button>
                    {dataset.warnings.length > 0 && (
                      <span className="warn" title={dataset.warnings.join("\n")}>
                        {" "}
                        ⚠
                      </span>
                    )}
                  </td>
                  <td className="is-num">{dataset.row_count.toLocaleString()}</td>
                  <td className="is-num">{dataset.column_count}</td>
                  <td className="mono">
                    {dataset.encoding}
                    {dataset.delimiter === "\t" ? " · tab" : ""}
                  </td>
                  <td className="is-num">{formatBytes(dataset.size_bytes)}</td>
                  <td className="mono">{dataset.created_at?.slice(0, 19).replace("T", " ") ?? "—"}</td>
                  <td className="is-actions">
                    <button
                      type="button"
                      className="btn btn--danger"
                      onClick={() => void handleDelete(dataset.id)}
                    >
                      {t("data.delete")}
                    </button>
                  </td>
                </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {selectedId && (
        <CleaningPanel
          datasetId={selectedId}
          version={datasets.find((item) => item.id === selectedId)?.version ?? 1}
          columns={page?.columns ?? []}
          versions={versions}
          onApplied={() => {
            void refresh();
            if (selectedId) {
              void openDataset(selectedId);
            }
          }}
          onReloadVersions={() => {
            if (selectedId) {
              void listVersions(selectedId).then(setVersions).catch(() => setVersions([]));
            }
          }}
        />
      )}

      {page && (
        <section className="card card--plain">
          <header className="card__head">
            <div>
              <h2>{t("data.preview")}</h2>
              <p className="card__sub">
                {t("data.previewSub", {
                  shown: page.rows.length,
                  total: page.total_rows.toLocaleString(),
                })}
              </p>
            </div>
          </header>

          <div className="table-scroll">
            <table className="grid-table grid-table--dense">
              <thead>
                <tr>
                  {visibleColumns.map((column) => (
                    <th key={column.name} title={column.type}>
                      {column.name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {page.rows.map((row, index) => (
                  <tr key={String(row["__rid"] ?? index)}>
                    {visibleColumns.map((column) => (
                      <td key={column.name}>{formatCell(row[column.name] ?? null)}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {page.next_after_rid !== null && (
            <div className="toolbar toolbar--end">
              <button type="button" className="btn" onClick={() => void loadMore()}>
                {t("data.loadMore")}
              </button>
            </div>
          )}

          {stats && stats.columns.length > 0 && (
            <details className="stats">
              <summary>{t("data.stats")}</summary>
              <div className="table-scroll">
                <table className="grid-table grid-table--dense">
                  <thead>
                    <tr>
                      <th>{t("data.col.name")}</th>
                      <th>{t("data.statsCol.type")}</th>
                      <th className="is-num">{t("data.statsCol.count")}</th>
                      <th className="is-num">{t("data.statsCol.nullPct")}</th>
                      <th className="is-num">{t("data.statsCol.mean")}</th>
                      <th className="is-num">{t("data.statsCol.min")}</th>
                      <th className="is-num">{t("data.statsCol.q50")}</th>
                      <th className="is-num">{t("data.statsCol.max")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {stats.columns.map((column) => (
                      <tr key={column.name}>
                        <td>{column.name}</td>
                        <td className="mono">{column.type}</td>
                        <td className="is-num">{column.count ?? "—"}</td>
                        <td className="is-num">
                          {column.null_percentage === null
                            ? "—"
                            : `${column.null_percentage.toFixed(2)}%`}
                        </td>
                        <td className="is-num">
                          {column.average === null ? "—" : column.average.toFixed(4)}
                        </td>
                        <td className="is-num">{formatCell(column.minimum)}</td>
                        <td className="is-num">{formatCell(column.q50)}</td>
                        <td className="is-num">{formatCell(column.maximum)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          )}
        </section>
      )}
    </div>
  );
}
