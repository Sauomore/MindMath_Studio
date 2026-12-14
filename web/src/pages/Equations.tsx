import { useCallback, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "../api/client";
import { inspectEquation, listPresets, type InspectResponse, type Preset } from "../api/kernel";
import { Markdown } from "../components/Markdown";
import { Math } from "../components/Math";

const CATEGORY_LABEL: Record<string, string> = {
  algebraic: "equations.kind.algebraic",
  ode: "equations.kind.ode",
  ode_system: "equations.kind.ode_system",
  pde: "equations.kind.pde",
};

function splitNames(text: string): string[] {
  return text
    .split(/[,;\s]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

export function Equations() {
  const { t, i18n } = useTranslation();
  const isZh = (i18n.resolvedLanguage ?? "zh-CN").startsWith("zh");

  const [presets, setPresets] = useState<Preset[]>([]);
  const [selected, setSelected] = useState<Preset | null>(null);
  const [category, setCategory] = useState<string>("ode");

  const [expression, setExpression] = useState("dy/dt = k * y");
  const [dependent, setDependent] = useState("y");
  const [independent, setIndependent] = useState("t");
  const [parameters, setParameters] = useState("k");
  const [result, setResult] = useState<InspectResponse | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void listPresets()
      .then((items) => setPresets(items))
      .catch(() => setPresets([]));
  }, []);

  const categories = useMemo(() => {
    const seen: string[] = [];
    for (const preset of presets) {
      if (!seen.includes(preset.category)) {
        seen.push(preset.category);
      }
    }
    return seen;
  }, [presets]);

  const visible = useMemo(
    () => presets.filter((preset) => preset.category === category),
    [category, presets],
  );

  const applyPreset = useCallback(
    (preset: Preset) => {
      setSelected(preset);
      setExpression(preset.expression);
      setDependent(preset.dependent.join(", "));
      setIndependent(preset.independent.join(", "));
      setParameters(preset.params.join(", "));
      setResult(null);
      setError(null);
      setCategory(preset.category);
    },
    [],
  );

  const run = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const response = await inspectEquation({
        expression,
        dependent: splitNames(dependent),
        independent: splitNames(independent),
        parameters: splitNames(parameters),
      });
      setResult(response);
    } catch (cause) {
      setResult(null);
      setError(cause instanceof ApiError ? cause : new ApiError(null, String(cause)));
    } finally {
      setBusy(false);
    }
  }, [dependent, expression, independent, parameters]);

  return (
    <div className="stack">
      <section className="card">
        <header className="card__head">
          <div>
            <h2>{t("equations.library")}</h2>
            <p className="card__sub">{t("equations.librarySub")}</p>
          </div>
        </header>

        <div className="chip-row">
          {categories.map((key) => (
            <button
              key={key}
              type="button"
              className={`chip${category === key ? " is-active" : ""}`}
              onClick={() => setCategory(key)}
            >
              {t(CATEGORY_LABEL[key] ?? key)}
            </button>
          ))}
        </div>

        <div className="preset-grid">
          {visible.map((preset) => (
            <button
              key={preset.id}
              type="button"
              className={`preset-card${selected?.id === preset.id ? " is-active" : ""}`}
              onClick={() => applyPreset(preset)}
            >
              <span className="preset-card__name">{isZh ? preset.name_zh : preset.name_en}</span>
              <span className="preset-card__expr mono">{preset.display || preset.expression}</span>
            </button>
          ))}
        </div>

        {selected && (
          <div className="preset-detail">
            <h3>{isZh ? selected.name_zh : selected.name_en}</h3>
            <Markdown text={isZh ? selected.description_zh : selected.description_en} />
            {selected.latex && (
              <div className="latex-box">
                <span className="latex-box__label">{t("equations.latex")}</span>
                <Math tex={selected.latex} block />
              </div>
            )}
          </div>
        )}
      </section>

      <section className="card card--plain">
        <header className="card__head">
          <div>
            <h2>{t("equations.title")}</h2>
            <p className="card__sub">{t("equations.subtitle")}</p>
          </div>
        </header>

        <div className="field-row">
          <label className="field field--wide">
            <span>{t("equations.expression")}</span>
            <input
              type="text"
              value={expression}
              spellCheck={false}
              onChange={(event) => setExpression(event.target.value)}
            />
          </label>
        </div>

        <div className="field-row">
          <label className="field field--narrow">
            <span>{t("equations.dependent")}</span>
            <input
              type="text"
              value={dependent}
              placeholder={t("equations.optional")}
              onChange={(event) => setDependent(event.target.value)}
            />
          </label>
          <label className="field field--narrow">
            <span>{t("equations.independent")}</span>
            <input
              type="text"
              value={independent}
              placeholder={t("equations.optional")}
              onChange={(event) => setIndependent(event.target.value)}
            />
          </label>
          <label className="field">
            <span>{t("equations.parameters")}</span>
            <input
              type="text"
              value={parameters}
              placeholder={t("equations.optional")}
              onChange={(event) => setParameters(event.target.value)}
            />
          </label>
          <button type="button" className="btn btn--primary" onClick={() => void run()} disabled={busy}>
            {busy ? t("equations.running") : t("equations.parse")}
          </button>
        </div>

        {error && (
          <div className="alert" role="alert">
            <strong>{t("equations.errorTitle")}</strong>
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
              <h2>{t("equations.result")}</h2>
              <p className="card__sub">{t(CATEGORY_LABEL[result.kind] ?? result.kind)}</p>
            </div>
          </header>

          <div className="latex-box">
            <span className="latex-box__label">{t("equations.latex")}</span>
            <Math tex={result.latex} block />
            <code className="latex-box__raw">{result.latex}</code>
          </div>

          <dl className="kv">
            <div>
              <dt>{t("equations.kindLabel")}</dt>
              <dd className="mono">{result.kind}</dd>
            </div>
            <div>
              <dt>{t("equations.order")}</dt>
              <dd className="mono">{result.order}</dd>
            </div>
            <div>
              <dt>{t("equations.linear")}</dt>
              <dd>{result.linear ? t("equations.yes") : t("equations.no")}</dd>
            </div>
            <div>
              <dt>{t("equations.autonomous")}</dt>
              <dd>{result.autonomous ? t("equations.yes") : t("equations.no")}</dd>
            </div>
            <div>
              <dt>{t("equations.dependentLabel")}</dt>
              <dd className="mono">{result.dependent.join(", ") || "—"}</dd>
            </div>
            <div>
              <dt>{t("equations.independentLabel")}</dt>
              <dd className="mono">{result.independent.join(", ") || "—"}</dd>
            </div>
            <div>
              <dt>{t("equations.parametersLabel")}</dt>
              <dd className="mono">{result.parameters.join(", ") || "—"}</dd>
            </div>
            <div>
              <dt>{t("equations.nodes")}</dt>
              <dd className="mono">{result.nodes}</dd>
            </div>
          </dl>

          {result.warnings.length > 0 && (
            <div className="alert alert--warn">
              <strong>{t("equations.warnings")}</strong>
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
