"use client";

export type ClusterGroup = {
  id: string;
  number: number;
  color: string;
  count: number;
  event_ids: string[];
  latitude: number;
  longitude: number;
  max_magnitude: number;
  min_depth: number;
  max_depth: number;
  first_event: string;
  last_event: string;
};
export type Clustering = {
  parameters: { eps_km: number; depth_eps_km: number; min_samples: number };
  groups: ClusterGroup[];
  noise_count: number;
  analyzed_count: number;
};

export default function ClusteringPanel({
  data,
  selectedId,
  onSelect,
  english,
  loading,
}: {
  data: Clustering | null;
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  english: boolean;
  loading: boolean;
}) {
  const t = (es: string, en: string) => (english ? en : es);
  return (
    <section
      className="clustering-panel"
      aria-label={t("Agrupación espacial", "Spatial grouping")}
    >
      <div className="cluster-heading">
        <div>
          <div className="eyebrow">
            DBSCAN / {t("ANÁLISIS DESCRIPTIVO", "DESCRIPTIVE ANALYSIS")}
          </div>
          <h3>{t("Concentraciones de eventos", "Event concentrations")}</h3>
          <p>
            {t(
              "Agrupación por cercanía horizontal y profundidad similar sobre los filtros activos. No representa un pronóstico ni un nivel de riesgo.",
              "Horizontal proximity and similar-depth grouping over active filters. It does not represent a forecast or a risk level.",
            )}
          </p>
        </div>
        {selectedId && (
          <button onClick={() => onSelect(null)}>
            {t("Ver todos los eventos", "View all events")}
          </button>
        )}
      </div>
      <div className="cluster-summary">
        <span>
          <b>{loading ? "…" : (data?.groups.length ?? "—")}</b>{" "}
          {t("grupos", "groups")}
        </span>
        <span>
          <b>{loading ? "…" : (data?.noise_count ?? "—")}</b>{" "}
          {t("eventos sin grupo", "ungrouped events")}
        </span>
        {data && (
          <span>
            {t("Horizontal", "Horizontal")} <b>{data.parameters.eps_km} km</b> ·{" "}
            {t("Vertical", "Vertical")} <b>{data.parameters.depth_eps_km} km</b>{" "}
            · {t("Mínimo local", "Local minimum")}{" "}
            <b>{data.parameters.min_samples}</b>
          </span>
        )}
      </div>
      <p className="cluster-help">
        {t(
          "Los vecinos cumplen ambas tolerancias. El encadenamiento puede producir grupos con mayor extensión horizontal o vertical. El tiempo se limita mediante el filtro de período.",
          "Neighbors satisfy both tolerances. Chaining may produce groups with larger horizontal or vertical spans. Time is limited through the period filter.",
        )}
      </p>
      <div className="cluster-grid" aria-busy={loading}>
        {!loading && !data?.groups.length && (
          <p className="empty">
            {t(
              "Sin grupos para estos filtros y parámetros.",
              "No groups for these filters and parameters.",
            )}
          </p>
        )}
        {data?.groups.map((group) => (
          <button
            key={group.id}
            className={`cluster-card ${selectedId === group.id ? "selected" : ""}`}
            aria-pressed={selectedId === group.id}
            onClick={() => onSelect(selectedId === group.id ? null : group.id)}
          >
            <div className="cluster-card-title">
              <i style={{ background: group.color }} />
              <b>
                {t("Grupo", "Group")} {group.number}
              </b>
              <span>
                {group.count} {t("eventos", "events")}
              </span>
            </div>
            <div className="cluster-card-values">
              <span>
                {t("Magnitud máx.", "Max magnitude")}{" "}
                <b>M {group.max_magnitude.toFixed(1)}</b>
              </span>
              <span>
                {t("Profundidad", "Depth")}{" "}
                <b>
                  {group.min_depth}–{group.max_depth} km
                </b>
              </span>
            </div>
            <small>
              {new Date(group.first_event).toLocaleDateString(
                english ? "en-US" : "es-PA",
                { timeZone: "America/Panama" },
              )}{" "}
              →{" "}
              {new Date(group.last_event).toLocaleDateString(
                english ? "en-US" : "es-PA",
                { timeZone: "America/Panama" },
              )}
            </small>
          </button>
        ))}
      </div>
    </section>
  );
}
