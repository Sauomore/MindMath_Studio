import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { apiGet, ApiError } from "../api/client";
import type { HealthResponse } from "../api/types";

interface FieldProps {
  label: string;
  value: string;
  mono?: boolean;
  tone?: "ok" | "warn" | "plain";
}

function Field({ label, value, mono = false, tone = "plain" }: FieldProps) {
  return (
    <div className="field">
      <span className="field__label">{label}</span>
      <span className={`field__value${mono ? " is-mono" : ""}${tone !== "plain" ? ` is-${tone}` : ""}`}>
        {value}
      </span>
    </div>
  );
}

export function Workbench() {
  const { t } = useTranslation();
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setHealth(await apiGet<HealthResponse>("/api/v2/health"));
    } catch (cause) {
      setError(cause instanceof ApiError ? cause : new ApiError(null, String(cause)));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <section className="card">
      <header className="card__head">
        <div>
          <h2>{t("status.title")}</h2>
          <p className="card__sub">{t("status.subtitle")}</p>
        </div>
        <button type="button" className="btn" onClick={() => void load()} disabled={loading}>
          {t("status.refresh")}
        </button>
      </header>

      {loading && <p className="muted">{t("status.loading")}</p>}

      {error && (
        <div className="alert" role="alert">
          <strong>{t("status.error")}</strong>
          <code>{error.code}</code>
          <span>{error.message}</span>
          <span className="muted">
            {t("status.traceId")}: {error.traceId}
          </span>
        </div>
      )}

      {health && (
        <div className="grid">
          <Field label={t("status.version")} value={health.version} mono />
          <Field label={t("status.mode")} value={health.mode} mono />
          <Field
            label={t("status.dbSchema")}
            value={health.db_schema > 0 ? `v${health.db_schema}` : "—"}
            mono
            tone={health.db_schema > 0 ? "ok" : "warn"}
          />
          <Field
            label={t("status.presets")}
            value={`${health.preset_equations}`}
            mono
            tone={health.preset_equations > 0 ? "ok" : "warn"}
          />
          <Field
            label={t("status.webDist")}
            value={health.web_dist ? t("status.present") : t("status.missing")}
            tone={health.web_dist ? "ok" : "warn"}
          />
          <Field
            label={t("status.uptime")}
            value={`${health.uptime_s.toFixed(1)} ${t("common.seconds")}`}
            mono
          />
          <div className="field field--wide">
            <span className="field__label">{t("status.dataRoot")}</span>
            <span className="field__value is-mono">{health.data_root}</span>
          </div>
        </div>
      )}
    </section>
  );
}
