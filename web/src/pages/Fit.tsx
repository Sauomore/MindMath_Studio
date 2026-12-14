import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "../api/client";
import { getRows, listDatasets, type DatasetSummary } from "../api/datasets";
import { fitModel, type FitResponse } from "../api/kernel";
import { Chart, type Series } from "../components/Chart";
import { Math } from "../components/Math";

const PRESETS = [
  { key: "linear", model: "y = m * x + c", p0: "m = 1, c = 0" },
  { key: "exponential", model: "y = a * exp(-b * x)", p0: "a = 1, b = 1" },
  { key: "gaussian", model: "y = a * exp(-((x - mu)**2) / (2 * sigma**2))", p0: "a = 1, mu = 0, sigma = 1" },
  { key: "power", model: "y = a * x**b", p0: "a = 1, b = 1" },
  { key: "logistic", model: "y = K / (1 + exp(-r * (x - x0)))", p0: "K = 1, r = 1, x0 = 0" },
];

function parseNumberList(text: string): number[] {
  return text
    .split(/[\s,;，]+/)
    .map((item) => item.trim())
    .filter(Boolean)
    .map((item) => Number(item));
}

function parseInitial(text: string): Record<string, number> {
  const result: Record<string, number> = {};
  for (const chunk of text.split(/[,;，]/)) {
    const trimmed = chunk.trim();
    if (!trimmed) {
      continue;
    }
    const [name, raw] = trimmed.split("=");
    if (!name || raw === undefined) {
      throw new Error(`无法解析初始值「${trimmed}」，请写成 a = 1`);
    }
    const value = Number(raw.trim());
    if (!Number.isFinite(value)) {
      throw new Error(`初始值 ${name.trim()} = ${raw.trim()} 不是有效数字`);
    }
    result[name.trim()] = value;
  }
  return result;
}

export function Fit() {
  const { t } = useTranslation();
  const [model, setModel] = useState(PRESETS[1]?.model ?? "");
  const [p0Text, setP0Text] = useState(PRESETS[1]?.p0 ?? "");
  const [xText, setXText] = useState("");
  const [yText, setYText] = useState("");
  const [result, setResult] = useState<FitResponse | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const [datasets, setDatasets] = useState<DatasetSummary[] | null>(null);
  const [sourceId, setSourceId] = useState("");
  const [xColumn, setXColumn] = useState("");
  const [yColumn, setYColumn] = useState("");
  const [columns, setColumns] = useState<string[]>([]);

  const applyPreset = useCallback((key: string) => {
    const preset = PRESETS.find((item) => item.key === key);
    if (!preset) {
      return;
    }
    setModel(preset.model);
    setP0Text(preset.p0);
    setResult(null);
    setError(null);
  }, []);

  const loadDatasets = useCallback(async () => {
    if (datasets !== null) {
      return;
    }
    try {
      setDatasets(await listDatasets());
    } catch {
      setDatasets([]);
    }
  }, [datasets]);

  const pickDataset = useCallback(async (id: string) => {
    setSourceId(id);
    setColumns([]);
    setXColumn("");
    setYColumn("");
    if (!id) {
      return;
    }
    try {
      const page = await getRows(id, { limit: 1 });
      const names = page.columns.filter((column) => !column.hidden).map((column) => column.name);
      setColumns(names);
      setXColumn(names[0] ?? "");
      setYColumn(names[1] ?? names[0] ?? "");
    } catch {
      setColumns([]);
    }
  }, []);

  const loadColumns = useCallback(async () => {
    if (!sourceId || !xColumn || !yColumn) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const page = await getRows(sourceId, { limit: 20000 });
      const xs: number[] = [];
      const ys: number[] = [];
      for (const row of page.rows) {
        const xValue = Number(row[xColumn]);
        const yValue = Number(row[yColumn]);
        if (Number.isFinite(xValue) && Number.isFinite(yValue)) {
          xs.push(xValue);
          ys.push(yValue);
        }
      }
      setXText(xs.join(", "));
      setYText(ys.join(", "));
    } catch (cause) {
      setError(cause instanceof ApiError ? cause : new ApiError(null, String(cause)));
    } finally {
      setBusy(false);
    }
  }, [sourceId, xColumn, yColumn]);

  const run = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const xs = parseNumberList(xText);
      const ys = parseNumberList(yText);
      if (xs.length !== ys.length) {
        throw new Error(t("fit.lengthMismatch", { x: xs.length, y: ys.length }));
      }
      const response = await fitModel({
        model,
        x: xs,
        y: ys,
        p0: parseInitial(p0Text),
      });
      setResult(response);
    } catch (cause) {
      setResult(null);
      setError(cause instanceof ApiError ? cause : new ApiError(null, String(cause)));
    } finally {
      setBusy(false);
    }
  }, [model, p0Text, t, xText, yText]);

  const series = useMemo<Series[]>(() => {
    if (!result) {
      return [];
    }
    const xs = parseNumberList(xText);
    const observed: Array<[number, number]> = xs
      .map((x, index) => [x, parseNumberList(yText)[index] ?? NaN] as [number, number])
      .filter(([x]) => Number.isFinite(x));
    const fitted: Array<[number, number]> = xs.map((x, index) => [x, result.predictions[index] ?? NaN]);
    const sortedObserved = [...observed].sort((a, b) => a[0] - b[0]);
    const sortedFitted = [...fitted].sort((a, b) => a[0] - b[0]);
    return [
      { label: t("fit.observed"), points: sortedObserved, dashed: false },
      { label: t("fit.fitted"), points: sortedFitted },
    ];
  }, [result, t, xText, yText]);

  const formatStat = (value: number | null, digits = 6) =>
    value === null ? t("fit.undefined") : value.toFixed(digits);

  return (
    <div className="stack">
      <section className="card">
        <header className="card__head">
          <div>
            <h2>{t("fit.title")}</h2>
            <p className="card__sub">{t("fit.subtitle")}</p>
          </div>
        </header>

        <div className="field-row">
          <label className="field">
            <span>{t("fit.preset")}</span>
            <select defaultValue="exponential" onChange={(event) => applyPreset(event.target.value)}>
              {PRESETS.map((preset) => (
                <option key={preset.key} value={preset.key}>
                  {t(`fit.presets.${preset.key}`)}
                </option>
              ))}
            </select>
          </label>
          <label className="field field--wide">
            <span>{t("fit.model")}</span>
            <input
              type="text"
              value={model}
              spellCheck={false}
              onChange={(event) => setModel(event.target.value)}
            />
          </label>
          <label className="field">
            <span>{t("fit.p0")}</span>
            <input
              type="text"
              value={p0Text}
              spellCheck={false}
              placeholder={t("fit.p0Hint")}
              onChange={(event) => setP0Text(event.target.value)}
            />
          </label>
        </div>

        <div className="field-row">
          <label className="field">
            <span>{t("fit.source")}</span>
            <select
              value={sourceId}
              onClick={() => void loadDatasets()}
              onChange={(event) => void pickDataset(event.target.value)}
            >
              <option value="">{t("fit.sourceManual")}</option>
              {(datasets ?? []).map((dataset) => (
                <option key={dataset.id} value={dataset.id}>
                  {dataset.name}
                </option>
              ))}
            </select>
          </label>
          {columns.length > 0 && (
            <>
              <label className="field field--narrow">
                <span>{t("fit.xColumn")}</span>
                <select value={xColumn} onChange={(event) => setXColumn(event.target.value)}>
                  {columns.map((name) => (
                    <option key={name} value={name}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field field--narrow">
                <span>{t("fit.yColumn")}</span>
                <select value={yColumn} onChange={(event) => setYColumn(event.target.value)}>
                  {columns.map((name) => (
                    <option key={name} value={name}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>
              <button type="button" className="btn" onClick={() => void loadColumns()} disabled={busy}>
                {t("fit.loadColumns")}
              </button>
            </>
          )}
        </div>

        <div className="field-row">
          <label className="field field--wide">
            <span>{t("fit.x")}</span>
            <textarea
              rows={3}
              value={xText}
              spellCheck={false}
              placeholder={t("fit.dataHint")}
              onChange={(event) => setXText(event.target.value)}
            />
          </label>
          <label className="field field--wide">
            <span>{t("fit.y")}</span>
            <textarea
              rows={3}
              value={yText}
              spellCheck={false}
              placeholder={t("fit.dataHint")}
              onChange={(event) => setYText(event.target.value)}
            />
          </label>
        </div>

        <div className="toolbar toolbar--end">
          <button type="button" className="btn btn--primary" onClick={() => void run()} disabled={busy}>
            {busy ? t("fit.running") : t("fit.run")}
          </button>
        </div>

        {error && (
          <div className="alert" role="alert">
            <strong>{t("fit.errorTitle")}</strong>
            <code>{error.code}</code>
            <span>{error.message}</span>
            {error.hint && <span className="muted">{error.hint}</span>}
          </div>
        )}
      </section>

      {result && (
        <section className="card card--plain">
          <header className="card__head">
            <div>
              <h2>{t("fit.result")}</h2>
              <p className="card__sub">{t("fit.resultSub", { n: result.n, dof: result.dof })}</p>
            </div>
          </header>

          {result.latex && (
            <div className="latex-box">
              <span className="latex-box__label">LaTeX</span>
              <Math tex={result.latex} block />
            </div>
          )}

          <Chart series={series} xLabel="x" yLabel="y" />

          <div className="table-scroll table-scroll--x">
            <table className="grid-table grid-table--dense">
              <thead>
                <tr>
                  <th>{t("fit.param")}</th>
                  <th className="is-num">{t("fit.value")}</th>
                  <th className="is-num">{t("fit.stdError")}</th>
                </tr>
              </thead>
              <tbody>
                {result.params.map((parameter) => (
                  <tr key={parameter.name}>
                    <td className="mono">{parameter.name}</td>
                    <td className="is-num">{parameter.value.toPrecision(8)}</td>
                    <td className="is-num">
                      {parameter.standard_error === null
                        ? t("fit.undefined")
                        : parameter.standard_error.toPrecision(4)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <dl className="kv">
            <div>
              <dt>R²</dt>
              <dd className="mono">{formatStat(result.r2)}</dd>
            </div>
            <div>
              <dt>RMSE</dt>
              <dd className="mono">{result.rmse.toPrecision(6)}</dd>
            </div>
            <div>
              <dt>SSE</dt>
              <dd className="mono">{result.sse.toExponential(3)}</dd>
            </div>
            <div>
              <dt>AIC</dt>
              <dd className="mono">{formatStat(result.aic, 3)}</dd>
            </div>
            <div>
              <dt>BIC</dt>
              <dd className="mono">{formatStat(result.bic, 3)}</dd>
            </div>
          </dl>

          {result.warnings.length > 0 && (
            <div className="alert alert--warn">
              <strong>{t("fit.warnings")}</strong>
              {result.warnings.map((warning) => (
                <span key={warning}>{warning}</span>
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
