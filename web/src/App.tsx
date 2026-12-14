import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Icon, type IconName } from "./components/Icon";
import { RoadmapCard } from "./components/RoadmapCard";
import { SUPPORTED_LANGUAGES, type SupportedLanguage } from "./i18n";
import { Datasets } from "./pages/Datasets";
import { Equations } from "./pages/Equations";
import { Fit } from "./pages/Fit";
import { Solve } from "./pages/Solve";
import { Workbench } from "./pages/Workbench";

interface NavItem {
  key: string;
  icon: IconName;
  ready: boolean;
}

const NAV: NavItem[] = [
  { key: "workbench", icon: "grid", ready: true },
  { key: "data", icon: "table", ready: true },
  { key: "equations", icon: "function", ready: true },
  { key: "solve", icon: "play", ready: true },
  { key: "fit", icon: "chart", ready: true },
  { key: "ml", icon: "robot", ready: false },
  { key: "results", icon: "file", ready: false },
  { key: "settings", icon: "gear", ready: false },
];

const LANGUAGE_LABELS: Record<SupportedLanguage, string> = {
  "zh-CN": "中文",
  "en-US": "English",
};

export default function App() {
  const { t, i18n } = useTranslation();
  const [active, setActive] = useState("workbench");
  const current = (i18n.resolvedLanguage ?? "zh-CN") as SupportedLanguage;

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand__mark">MM</span>
          <div>
            <div className="brand__name">{t("app.name")}</div>
            <div className="brand__tag">{t("app.tagline")}</div>
          </div>
        </div>

        <nav className="nav" aria-label={t("app.name")}>
          {NAV.map((item) => (
            <button
              key={item.key}
              type="button"
              className={`nav__item${active === item.key ? " is-active" : ""}${
                item.ready ? "" : " is-planned"
              }`}
              onClick={() => setActive(item.key)}
              aria-current={active === item.key ? "page" : undefined}
            >
              <Icon name={item.icon} />
              <span>{t(`nav.${item.key}`)}</span>
              {!item.ready && <em className="nav__badge">{t("nav.comingSoon")}</em>}
            </button>
          ))}
        </nav>

        <div className="sidebar__foot">
          <span className="phase">{t("app.phase")}</span>
        </div>
      </aside>

      <main className="main">
        <header className="topbar">
          <h1>{t(`nav.${active}`)}</h1>
          <label className="lang">
            <span>{t("common.language")}</span>
            <select
              value={current}
              onChange={(event) => void i18n.changeLanguage(event.target.value)}
            >
              {SUPPORTED_LANGUAGES.map((code) => (
                <option key={code} value={code}>
                  {LANGUAGE_LABELS[code]}
                </option>
              ))}
            </select>
          </label>
        </header>

        <div className="content">
          {active === "workbench" ? (
            <div className="stack">
              <Workbench />
              <RoadmapCard />
            </div>
          ) : active === "data" ? (
            <Datasets />
          ) : active === "equations" ? (
            <Equations />
          ) : active === "solve" ? (
            <Solve />
          ) : active === "fit" ? (
            <Fit />
          ) : (
            <section className="card">
              <h2>{t(`nav.${active}`)}</h2>
              <p className="muted">{t("nav.comingSoon")} · {t("app.phase")}</p>
            </section>
          )}
        </div>

        <footer className="foot">{t("footer.builtWith")}</footer>
      </main>
    </div>
  );
}
