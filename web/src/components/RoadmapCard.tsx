import { useTranslation } from "react-i18next";

const ITEMS = ["data", "kernel", "solve", "dist"] as const;

export function RoadmapCard() {
  const { t } = useTranslation();
  return (
    <section className="card card--plain">
      <header className="card__head">
        <div>
          <h2>{t("roadmap.title")}</h2>
          <p className="card__sub">{t("roadmap.subtitle")}</p>
        </div>
      </header>
      <ul className="roadmap">
        {ITEMS.map((item) => (
          <li key={item} className="roadmap__item">
            <span className="roadmap__dot" aria-hidden="true" />
            <span>{t(`roadmap.${item}`)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
