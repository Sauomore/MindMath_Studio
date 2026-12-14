import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "../api/client";
import { getRows, listDatasets, type DatasetSummary } from "../api/datasets";
import { solveOde, type OdeSolveResponse } from "../api/kernel";
import { Chart, type Series } from "../components/Chart";

/** 预设：直接可求解，避免用户在空表单上手足无措。 */
const PRESETS = [
  {
    key: "growth",
    expression: "dy/dt = k * y",
    params: "k = 1",
    t0: "0",
    t1: "3",
    y0: "1",
    dependent: "y",
  },
  {
    key: "decay",
    expression: "dy/dt = -k * y",
    params: "k = 0.5",
    t0: "0",
    t1: "10",
    y0: "2",
    dependent: "y",
  },
  {
    key: "harmonic",
    expression: "d2y/dt2 + omega**2 * y = 0",
    params: "omega = 2",
    t0: "0",
    t1: "6.283185307",
    y0: "1, 0",
    dependent: "y",
  },
  {
    key: "damped",
    expression: "d2y/dt2 + 2*zeta*omega*dy/dt + omega**2*y = 0",
    params: "zeta = 0.1, omega = 2",
    t0: "0",
    t1: "10",
    y0: "1, 0",
    dependent: "y",
  },
  {
    key: "logistic",
    expression: "dy/dt = r * y * (1 - y / K)",
    params: "r = 1, K = 10",
    t0: "0",
    t1: "8",
    y0: "0.5",
    dependent: "y",
  },
  {
    key: "lorenz",
    expression: "dx/dt = sigma*(y-x); dy/dt = x*(rho-z)-y; dz/dt = x*y-beta*z",
    params: "sigma = 10, rho = 28, beta = 2.6666667",
    t0: "0",
    t1: "25",
    y0: "1, 1, 1",
    dependent: "",
  },
];

function parseParameterText(text: string): Record<string, number> {
  const result: Record<string, number> = {};
  for (const chunk of text.split(/[,;，]/)) {
    const trimmed = chunk.trim();
    if (!trimmed) {
      continue;
    }
    const [name, raw] = trimmed.split("=");
    if (!name || raw === undefined) {
      throw new Error(`无法解析参数「${trimmed}」，请写成 k = 1`);
    }
    const value = Number(raw.trim());
    if (!Number.isFinite(value)) {
      throw new Error(`参数 ${name.trim()} 的取值「${raw.trim()}」不是有效数字`);
    }
    result[name.trim()] = value;
  }
  return result;
}

export function Solve() {
  const { t } = useTranslation();
  const [expression, setExpression] = useState(PRESETS[0]?.expression ?? "");
  const [paramsText, setParamsText] = useState(PRESETS[0]?.params ?? "");
  const [t0, setT0] = useState(PRESETS[0]?.t0 ?? "0");
  const [t1, setT1] = useState(PRESETS[0]?.t1 ?? "3");
  const [y0Text, setY0Text] = useState(PRESETS[0]?.y0 ?? "1");
  const [dependent, setDependent] = useState(PRESETS[0]?.dependent ?? "");
  const [points, setPoints] = useState(400);
  const [result, setResult] = useState<OdeSolveResponse | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const [datasets, setDatasets] = useState<DatasetSummary[] | null>(null);
  const [overlayId, setOverlayId] = useState("");
  const [overlay, setOverlay] = useState<Array<[number, number]> | null>(null);

  const applyPreset = useCallback((key: string) => {
    const preset = PRESETS.find((item) => item.key === key);
    if (!preset) {
      return;
    }
    setExpression(preset.expression);
    setParamsText(preset.params);
    setT0(preset.t0);
    setT1(preset.t1);
    setY0Text(preset.y0);
    setDependent(preset.dependent);
    setResult(null);
    setError(null);
  }, []);

  const run = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const response = await solveOde({
        expression,
        t_span: [Number(t0), Number(t1)],
        y0: y0Text
          .split(/[,，\s]+/)
          .filter(Boolean)
          .map((item) => Number(item)),
        params: parseParameterText(paramsText),
        points,
        dependent: dependent ? [dependent] : [],
      });
      setResult(response);
    } catch (cause) {
      setResult(null);
      setError(cause instanceof ApiError ? cause : new ApiError(null, String(cause)));
    } finally {
      setBusy(false);
    }
  }, [dependent, expression, paramsText, points, t0, t1, y0Text]);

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

  const loadOverlay = useCallback(async (id: string) => {
    setOverlayId(id);
    if (!id) {
      setOverlay(null);
      return;
    }
    try {
      const page = await getRows(id, { limit: 2000 });
      // 取前两个数值列作为 (x, y)：不去猜列名，猜测只会带来更难查的错误
      const numeric = page.columns
        .filter((column) => !column.hidden)
        .filter((column) => page.rows.some((row) => typeof row[column.name] === "number"));
      const xColumn = numeric[0];
      const yColumn = numeric[1];
      if (!xColumn || !yColumn) {
        setOverlay(null);
        return;
      }
      const points = page.rows
        .map((row) => [Number(row[xColumn.name]), Number(row[yColumn.name])] as [number, number])
        .filter(([x, y]) => Number.isFinite(x) && Number.isFinite(y));
      setOverlay(points.length > 0 ? points : null);
    } catch {
      setOverlay(null);
    }
  }, []);

  const series = useMemo<Series[]>(() => {
    if (!result) {
      return [];
    }
    const base: Series[] = result.labels.map((label) => ({
      label,
      points: result.t.map((moment, index) => [moment, result.series[label]?.[index] ?? NaN]),
    }));
    if (overlay && overlay.length > 0) {
      base.push({ label: t("solve.overlay"), points: overlay, dashed: true });
    }
    return base;
  }, [overlay, result, t]);

  return (
    <div className="stack">
      <section className="card">
        <header className="card__head">
          <div>
            <h2>{t("solve.title")}</h2>
            <p className="card__sub">{t("solve.subtitle")}</p>
          </div>
        </header>

        <div className="field-row">
          <label className="field">
            <span>{t("solve.preset")}</span>
            <select
              defaultValue="growth"
              onChange={(event) => applyPreset(event.target.value)}
            >
              {PRESETS.map((preset) => (
                <option key={preset.key} value={preset.key}>
                  {t(`solve.presets.${preset.key}`)}
                </option>
              ))}
            </select>
          </label>
          <label className="field field--wide">
            <span>{t("solve.expression")}</span>
            <input
              type="text"
              value={expression}
              spellCheck={false}
              onChange={(event) => setExpression(event.target.value)}
            />
          </label>
        </div>

        <div className="field-row">
          <label className="field">
            <span>{t("solve.params")}</span>
            <input
              type="text"
              value={paramsText}
              spellCheck={false}
              placeholder={t("solve.paramsHint")}
              onChange={(event) => setParamsText(event.target.value)}
            />
          </label>
          <label className="field field--narrow">
            <span>{t("solve.t0")}</span>
            <input type="number" value={t0} onChange={(event) => setT0(event.target.value)} />
          </label>
          <label className="field field--narrow">
            <span>{t("solve.t1")}</span>
            <input type="number" value={t1} onChange={(event) => setT1(event.target.value)} />
          </label>
          <label className="field field--narrow">
            <span>{t("solve.y0")}</span>
            <input type="text" value={y0Text} onChange={(event) => setY0Text(event.target.value)} />
          </label>
          <label className="field field--narrow">
            <span>{t("solve.dependent")}</span>
            <input
              type="text"
              value={dependent}
              placeholder="y"
              onChange={(event) => setDependent(event.target.value)}
            />
          </label>
          <label className="field field--narrow">
            <span>{t("solve.points")}</span>
            <input
              type="number"
              min={2}
              max={20000}
              value={points}
              onChange={(event) => setPoints(Number(event.target.value))}
            />
          </label>
        </div>

        <div className="toolbar toolbar--end">
          <button type="button" className="btn btn--primary" onClick={() => void run()} disabled={busy}>
            {busy ? t("solve.running") : t("solve.run")}
          </button>
        </div>

        {error && (
          <div className="alert" role="alert">
            <strong>{t("solve.errorTitle")}</strong>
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
              <h2>{t("solve.result")}</h2>
              <p className="card__sub">
                {t("solve.methodLine", {
                  method: result.method,
                  order: result.order,
                  count: result.t.length,
                })}
              </p>
            </div>
            <button type="button" className="btn" onClick={() => void loadDatasets()}>
              {t("solve.compare")}
            </button>
          </header>

          {overlayId === "" && datasets && datasets.length > 0 && (
            <div className="field-row">
              <label className="field">
                <span>{t("solve.overlay")}</span>
                <select value={overlayId} onChange={(event) => void loadOverlay(event.target.value)}>
                  <option value="">{t("solve.none")}</option>
                  {datasets.map((dataset) => (
                    <option key={dataset.id} value={dataset.id}>
                      {dataset.name}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          )}

          <Chart
            series={series}
            xLabel={result.independent}
            yLabel={result.labels[0] ?? "y"}
            markers={result.events.map((hit) => ({ x: hit.time, label: `${hit.label} = 0 @ ${hit.time.toFixed(4)}` }))}
          />

          <dl className="kv">
            <div>
              <dt>{t("solve.method")}</dt>
              <dd className="mono">{result.method}</dd>
            </div>
            <div>
              <dt>{t("solve.stiff")}</dt>
              <dd>{result.stiff ? t("solve.stiffYes") : t("solve.stiffNo")}</dd>
            </div>
            <div>
              <dt>{t("solve.ratio")}</dt>
              <dd className="mono">{result.stiffness_ratio.toExponential(2)}</dd>
            </div>
            <div>
              <dt>{t("solve.nfev")}</dt>
              <dd className="mono">{String(result.diagnostics.nfev ?? "—")}</dd>
            </div>
          </dl>

          {result.events.length > 0 && (
            <div className="table-scroll table-scroll--x">
              <table className="grid-table grid-table--dense">
                <thead>
                  <tr>
                    <th>{t("solve.eventLabel")}</th>
                    <th className="is-num">{t("solve.eventTime")}</th>
                    {result.labels.map((label) => (
                      <th key={label} className="is-num">
                        {label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {result.events.map((hit, index) => (
                    <tr key={`${hit.label}-${index}`}>
                      <td className="mono">{hit.label}</td>
                      <td className="is-num">{hit.time.toFixed(6)}</td>
                      {result.labels.map((label, position) => (
                        <td key={label} className="is-num">
                          {hit.state[position]?.toFixed(6) ?? "—"}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {result.warnings.length > 0 && (
            <div className="alert alert--warn">
              <strong>{t("solve.warnings")}</strong>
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
