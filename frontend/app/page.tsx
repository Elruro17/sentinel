"use client";
import { useEffect, useState, useCallback, useRef } from "react";
import dynamic from "next/dynamic";
import SubsurfaceView, { type Volume } from "../components/SubsurfaceView";
import AdminAccess from "../components/AdminAccess";
import GeminiSettings from "../components/GeminiSettings";
import ResearchPanel, {type ExposureLayers} from "../components/ResearchPanel";
import AgentPanel, { type AgentOption } from "../components/AgentPanel";
import TectonicPanel from "../components/TectonicPanel";
import PhysicalDataPanel from "../components/PhysicalDataPanel";
import type { Event } from "../components/SeismicMap";
import ClusteringPanel, {
  type Clustering,
} from "../components/ClusteringPanel";
const SeismicMap = dynamic(() => import("../components/SeismicMap"), {
  ssr: false,
});
type Health = {
  active_adapter: string;
  ingestion: { last_success: string | null; error: string | null };
};
export default function Home() {
  const [english, setEnglish] = useState(false),
    [events, setEvents] = useState<Event[]>([]),
    [health, setHealth] = useState<Health | null>(null),
    [selected, setSelected] = useState<Event | null>(null),
    [layer, setLayer] = useState("all"),
    [days, setDays] = useState("30"),
    [minimum, setMinimum] = useState("0"),
    [loading, setLoading] = useState(true),
    [error, setError] = useState(false),
    [adminOpen, setAdminOpen] = useState(false),
    [password, setPassword] = useState(""),
    [token, setToken] = useState(""),
    [source, setSource] = useState("igc"),
    [adminMessage, setAdminMessage] = useState(""),
    [adminBusy, setAdminBusy] = useState(false);
  const [clustering, setClustering] = useState<Clustering | null>(null),
    [selectedGroupId, setSelectedGroupId] = useState<string | null>(null),
    [showClusters, setShowClusters] = useState(false),
    [clusterEps, setClusterEps] = useState("25"),
    [clusterMinimum, setClusterMinimum] = useState("3");
  const [depthFrom, setDepthFrom] = useState("-10"),
    [depthTo, setDepthTo] = useState("800");
  const [volume, setVolume] = useState<Volume | null>(null);
  const [exposure,setExposure]=useState<ExposureLayers|null>(null);
  const [clusterDepth, setClusterDepth] = useState("3");
  const [providerVersion, setProviderVersion] = useState(0);
  const [agents, setAgents] = useState<AgentOption[]>([
    {
      id: "primary",
      label: "Sentinel",
      model: "gemini-3.8-flash",
      mode: "local",
      enabled: false,
      key_configured: false,
    },
  ]);
  const [agentId, setAgentId] = useState("primary");
  useEffect(() => {
    let active = true;
    fetch("/api/agent/provider")
      .then((r) => {
        if (!r.ok) throw Error();
        return r.json();
      })
      .then((data) => {
        if (active) {
          setAgents(data.agents);
          setAgentId((current) =>
            data.agents.some((a: AgentOption) => a.id === current)
              ? current
              : data.agents[0].id,
          );
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [providerVersion]);
  const requestVersion = useRef(0);
  const t = (es: string, en: string) => (english ? en : es);
  const load = useCallback(async () => {
    const version = ++requestVersion.current;
    try {
      const [a, b] = await Promise.all([
        fetch(
          `/api/events?days=${days}&min_magnitude=${minimum}&layer=${layer}&min_depth=${depthFrom}&max_depth=${depthTo}`,
        ),
        fetch("/api/health"),
      ]);
      if (!a.ok || !b.ok) throw Error();
      const [data, status] = await Promise.all([a.json(), b.json()]);
      if (version !== requestVersion.current) return;
      setEvents(data.events);
      setClustering(data.clustering);
      setVolume(data.volume);
      setHealth(status);
      setError(false);
    } catch {
      if (version === requestVersion.current) setError(true);
    } finally {
      if (version === requestVersion.current) setLoading(false);
    }
  }, [days, minimum, layer, depthFrom, depthTo]);
  useEffect(() => {
    setLoading(true);
    load();
    const timer = setInterval(load, 60000);
    return () => {
      clearInterval(timer);
      requestVersion.current++;
    };
  }, [load]);
  useEffect(() => {
    document.documentElement.lang = english ? "en" : "es";
  }, [english]);
  useEffect(() => {
    setSelected((previous) =>
      previous
        ? events.find((event) => event.id === previous.id) || null
        : null,
    );
  }, [events]);
  useEffect(() => {
    setSelectedGroupId((previous) =>
      clustering?.groups.some((group) => group.id === previous)
        ? previous
        : null,
    );
  }, [clustering]);
  const selectedGroup =
    clustering?.groups.find((group) => group.id === selectedGroupId) || null;
  const listedEvents = selectedGroup
    ? events.filter((event) => event.cluster_id === selectedGroup.id)
    : events;
  async function modelWithAgent(ids: string[]) {
    const response = await fetch("/api/agent/model", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        agent: agentId,
        event_ids: ids,
        language: english ? "English" : "Spanish",
        scope: {
          days: Number(days),
          min_magnitude: Number(minimum),
          layer,
          min_depth: Number(depthFrom),
          max_depth: Number(depthTo),
        },
      }),
    });
    const result = await response.json();
    if (!response.ok)
      throw Error(
        typeof result.detail === "string"
          ? result.detail
          : t("No se pudo modelar", "Modeling failed"),
      );
    setVolume(result.volume);
    return { model: result.model, run_id: result.report.run_id };
  }
  function selectGroup(id: string | null) {
    setSelectedGroupId(id);
    setSelected(null);
    if (id) setShowClusters(true);
  }
  async function adminAction(action: string) {
    setAdminBusy(true);
    setAdminMessage("");
    try {
      const response = await fetch(`/api/admin/${action}`, {
        method: action === "config" || action === "clustering" ? "PUT" : "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body:
          action === "login"
            ? JSON.stringify({ password })
            : action === "config"
              ? JSON.stringify({ active_adapter: source })
              : action === "clustering"
                ? JSON.stringify({
                    eps_km: Number(clusterEps),
                    depth_eps_km: Number(clusterDepth),
                    min_samples: Number(clusterMinimum),
                  })
                : undefined,
      });
      const result = await response.json();
      if (!response.ok) {
        if (response.status === 401 && action !== "login") setToken("");
        throw Error(
          typeof result.detail === "string"
            ? result.detail
            : t("Parámetros inválidos", "Invalid parameters"),
        );
      }
      if (action === "login") {
        setToken(result.token);
        setPassword("");
        const configResponse = await fetch("/api/clustering/config");
        if (configResponse.ok) {
          const config = await configResponse.json();
          setClusterEps(String(config.eps_km));
          setClusterDepth(String(config.depth_eps_km));
          setClusterMinimum(String(config.min_samples));
        }
        setSource(health?.active_adapter || "igc");
      }
      setAdminMessage(t("Operación completada", "Operation complete"));
      await load();
    } catch (e) {
      setAdminMessage(e instanceof Error ? e.message : "Error");
    } finally {
      setAdminBusy(false);
    }
  }
  const strongest = events.length
    ? Math.max(...events.map((x) => x.magnitude)).toFixed(1)
    : "—";
  return (
    <main>
      <aside className="rail">
        <a className="symbol" href="/" aria-label="Sentinel">
          S<span>◉</span>
        </a>
        <div className="rail-line" />
        <span className="vertical">SEISMIC INTELLIGENCE</span>
        <button
          className="rail-admin"
          onClick={() => setAdminOpen(!adminOpen)}
          aria-label={t("Administración", "Administration")}
          aria-expanded={adminOpen}
          aria-controls="administration-menu"
        >
          ⚙
        </button>
      </aside>
      <div className="workspace">
        <header>
          <div>
            <div className="eyebrow">CIVIL PROTECTION / PANAMÁ</div>
            <h1>
              SENTINEL<span className="version"> / 01</span>
            </h1>
          </div>
          <div className="header-actions">
            <span className="connection">
              <i className={error || health?.ingestion.error ? "bad" : ""} />
              {error
                ? t("Sin conexión", "Disconnected")
                : health?.ingestion.last_success
                  ? t("Observaciones conectadas", "Observations connected")
                  : t("Conectando fuente", "Connecting source")}
            </span>
            <button onClick={() => setEnglish(!english)}>
              {english ? "ES" : "EN"}
            </button>
          </div>
        </header>
        <section className="intro">
          <div>
            <div className="eyebrow">
              {t("CENTRO DE OBSERVACIÓN", "OBSERVATION CENTER")}
            </div>
            <h2>
              {t(
                "El territorio, en perspectiva.",
                "The territory, in perspective.",
              )}
            </h2>
            <p>
              {t(
                "Actividad sísmica registrada. Contexto para decisiones informadas.",
                "Recorded seismic activity. Context for informed decisions.",
              )}
            </p>
          </div>
          <span className="region">
            PA <small>UTC −05:00</small>
          </span>
        </section>
        <section className="metrics">
          <article>
            <span>{t("EVENTOS EN LA VISTA", "EVENTS IN VIEW")}</span>
            <strong>{loading ? "…" : events.length}</strong>
            <small>
              {t(
                "Según filtros activos · máximo 2.000",
                "Active filters · up to 2,000",
              )}
            </small>
          </article>
          <article>
            <span>{t("MAGNITUD MÁXIMA", "MAXIMUM MAGNITUDE")}</span>
            <strong>
              {strongest}
              <em> M</em>
            </strong>
            <small>
              {t(
                "Magnitud reportada por la fuente",
                "Source reported magnitude",
              )}
            </small>
          </article>
          <article>
            <span>{t("FUENTE ACTIVA", "ACTIVE SOURCE")}</span>
            <strong className="source">
              {health?.active_adapter.toUpperCase() || "—"}
            </strong>
            <small>
              {t(
                "Actualización de ingesta cada 5 min",
                "Ingestion refresh every 5 min",
              )}
            </small>
          </article>
          <article>
            <span>{t("ÚLTIMA SINCRONIZACIÓN", "LAST SYNCHRONIZATION")}</span>
            <strong className="time">
              {health?.ingestion.last_success
                ? new Date(health.ingestion.last_success).toLocaleTimeString(
                    english ? "en-US" : "es-PA",
                    {
                      timeZone: "America/Panama",
                      hour: "2-digit",
                      minute: "2-digit",
                    },
                  )
                : "—"}
            </strong>
            <small>{t("Hora de Panamá", "Panama time")}</small>
          </article>
        </section>
        <section className="control-bar">
          <div className="tabs">
            {["all", "shallow", "intermediate", "deep"].map((x, i) => (
              <button
                key={x}
                className={layer === x ? "active" : ""}
                onClick={() => setLayer(x)}
              >
                {
                  [
                    t("Todas las capas", "All layers"),
                    t("Superficial", "Shallow"),
                    t("Intermedia", "Intermediate"),
                    t("Profunda", "Deep"),
                  ][i]
                }
              </button>
            ))}
          </div>
          <div className="filters">
            <label>
              {t("Profundidad desde (km)", "Depth from (km)")}{" "}
              <input
                type="number"
                min="-10"
                max={depthTo}
                value={depthFrom}
                onChange={(e) => {
                  if (
                    e.target.value !== "" &&
                    Number(e.target.value) <= Number(depthTo)
                  )
                    setDepthFrom(e.target.value);
                }}
              />
            </label>
            <label>
              {t("Profundidad hasta (km)", "Depth to (km)")}{" "}
              <input
                type="number"
                min={depthFrom}
                max="800"
                value={depthTo}
                onChange={(e) => {
                  if (
                    e.target.value !== "" &&
                    Number(e.target.value) >= Number(depthFrom)
                  )
                    setDepthTo(e.target.value);
                }}
              />
            </label>
            <label>
              {t("Período", "Period")}{" "}
              <select value={days} onChange={(e) => setDays(e.target.value)}>
                {[1, 7, 30].map((d) => (
                  <option key={d} value={d}>
                    {d} {t("días", "days")}
                  </option>
                ))}
              </select>
            </label>
            <label>
              M ≥{" "}
              <select
                value={minimum}
                onChange={(e) => setMinimum(e.target.value)}
              >
                {[0, 2, 3, 4, 5].map((m) => (
                  <option key={m}>{m}</option>
                ))}
              </select>
            </label>
          </div>
        </section>
        {(error || health?.ingestion.error) && (
          <div role="alert" className="notice">
            {t(
              "La fuente no está disponible. Los datos almacenados pueden estar desactualizados.",
              "Source unavailable. Stored data may be outdated.",
            )}
          </div>
        )}
        <div className="map-mode">
          <span>{t("Color del mapa", "Map colors")}</span>
          <button
            aria-pressed={!showClusters}
            className={!showClusters ? "active" : ""}
            onClick={() => setShowClusters(false)}
          >
            {t("Profundidad", "Depth")}
          </button>
          <button
            aria-pressed={showClusters}
            className={showClusters ? "active" : ""}
            onClick={() => setShowClusters(true)}
          >
            {t("Grupos DBSCAN", "DBSCAN groups")}
          </button>
          {selectedGroup && (
            <button onClick={() => selectGroup(null)}>
              {t("Quitar selección", "Clear selection")}
            </button>
          )}
        </div>
        <section className="observation">
          <div className="map-panel">
            <SeismicMap
              events={events}
              selected={selected}
              onSelect={setSelected}
              english={english}
              showClusters={showClusters}
              selectedGroup={selectedGroup}
              volume={volume}
              exposure={exposure}
            />
            <div className="legend">
              {showClusters ? (
                <span>
                  {t(
                    "Colores por grupo · gris = sin grupo",
                    "Group colors · gray = ungrouped",
                  )}
                </span>
              ) : (
                <>
                  <span>
                    <i className="shallow" />
                    0–15 km
                  </span>
                  <span>
                    <i className="intermediate" />
                    &gt;15–30 km
                  </span>
                  <span>
                    <i className="deep" />
                    &gt;30 km
                  </span>
                </>
              )}
              <small>{t("Tamaño = magnitud", "Size = magnitude")}</small>
            </div>
          </div>
          <div className="event-panel">
            <div className="panel-heading">
              <h3>
                {selectedGroup
                  ? `${t("Grupo", "Group")} ${selectedGroup.number} · ${selectedGroup.count}`
                  : t("Registro sísmico", "Seismic record")}
              </h3>
              <span>{t("RECIENTES", "RECENT")}</span>
            </div>
            <div className="event-list">
              {loading && (
                <p className="empty">
                  {t("Consultando observaciones…", "Loading observations…")}
                </p>
              )}
              {!loading && !listedEvents.length && (
                <p className="empty">
                  {t(
                    "No hay eventos disponibles para estos filtros.",
                    "No events available for these filters.",
                  )}
                </p>
              )}
              {listedEvents.map((e) => (
                <button
                  key={e.id}
                  className={`event ${selected?.id === e.id ? "selected" : ""}`}
                  onClick={() => setSelected(e)}
                >
                  <span className={`magnitude ${e.layer}`}>
                    {e.magnitude.toFixed(1)}
                  </span>
                  <span className="event-copy">
                    <b>{e.place}</b>
                    <small>
                      {new Date(e.timestamp).toLocaleString(
                        english ? "en-US" : "es-PA",
                        { timeZone: "America/Panama" },
                      )}{" "}
                      · {e.depth} km
                    </small>
                    <small>
                      {e.status === "reviewed"
                        ? t("Revisado", "Reviewed")
                        : t(
                            "Preliminar / automático",
                            "Preliminary / automatic",
                          )}
                    </small>
                  </span>
                  <span className="arrow">↗</span>
                </button>
              ))}
            </div>
          </div>
        </section>
        <SubsurfaceView
          agents={agents}
          agentId={agentId}
          onAgentSelect={setAgentId}
          onModel={modelWithAgent}
          volume={volume}
          events={events}
          selectedGroupId={selectedGroupId}
          selected={selected}
          onSelect={setSelected}
          onClearSelection={() => setSelected(null)}
          english={english}
          groups={clustering?.groups || []}
          onGroupSelect={selectGroup}
        />
        <ClusteringPanel
          data={clustering}
          selectedId={selectedGroupId}
          onSelect={selectGroup}
          english={english}
          loading={loading}
        />
        <TectonicPanel english={english} token={token} onChange={load} />
        <PhysicalDataPanel english={english} token={token} />
        <ResearchPanel english={english} token={token} selected={selected} onLayers={setExposure} />
        <AgentPanel
          agents={agents}
          agentId={agentId}
          onAgentSelect={setAgentId}
          english={english}
          selectedEvent={selected}
          days={days}
          minimum={minimum}
          layer={layer}
          depthFrom={depthFrom}
          depthTo={depthTo}
        />
        {selected && (
          <section className="detail">
            <div>
              <span className="eyebrow">
                {t("OBSERVACIÓN SELECCIONADA", "SELECTED OBSERVATION")}
              </span>
              <h3>{selected.place}</h3>
              <p>
                {selected.latitude.toFixed(4)}°, {selected.longitude.toFixed(4)}
                ° · {selected.depth} km · H3 {selected.h3_cell}
              </p>
            </div>
            <a href={selected.url} target="_blank" rel="noopener noreferrer">
              {t("Consultar fuente", "View source")} ↗
            </a>
          </section>
        )}
        <section className="briefing">
          <span className="brief-icon">◎</span>
          <div>
            <div className="eyebrow">
              SENTINEL / {t("ESTADO ANALÍTICO", "ANALYTICAL STATUS")}
            </div>
            <h3>
              {t(
                "Observación antes de interpretación.",
                "Observation before interpretation.",
              )}
            </h3>
            <p>
              {t(
                "Los registros describen eventos observados. La población se explora como contexto; los experimentos de conteos no habilitan pronósticos validados ni un índice de riesgo.",
                "Records describe observed events. Population is geographic context; count experiments do not enable validated forecasts or a risk index.",
              )}
            </p>
          </div>
          <span className="badge">{t("FASE INICIAL", "INITIAL PHASE")}</span>
        </section>
        {adminOpen && (
          <section
            className="admin admin-drawer"
            id="administration-menu"
            role="dialog"
            aria-modal="false"
            aria-label={t("Administración", "Administration")}
          >
            <button
              autoFocus
              className="drawer-close"
              onClick={() => setAdminOpen(false)}
            >
              {t("Cerrar menú", "Close menu")} ×
            </button>
            <h3>
              {t(
                "Administración de fuentes y agrupación",
                "Feed and grouping administration",
              )}
            </h3>
            {!token ? (
              <AdminAccess english={english} onLogin={(value) => { setToken(value); setAdminMessage(""); }} />
            ) : (
              <div className="admin-controls">
                <select
                  aria-label={t("Fuente", "Source")}
                  value={source}
                  onChange={(e) => setSource(e.target.value)}
                >
                  <option value="igc">IGC · Panamá</option>
                  <option value="usgs">USGS · Región de Panamá</option>
                </select>
                <button
                  disabled={adminBusy}
                  onClick={() => adminAction("config")}
                >
                  {t("Guardar fuente", "Save source")}
                </button>
                <button
                  disabled={adminBusy}
                  onClick={() => adminAction("sync")}
                >
                  {t("Sincronizar", "Synchronize")}
                </button>
                <button onClick={() => setToken("")}>
                  {t("Cerrar sesión", "Sign out")}
                </button>
              </div>
            )}
            {token && (
              <form
                className="cluster-config"
                onSubmit={(e) => {
                  e.preventDefault();
                  adminAction("clustering");
                }}
              >
                <label>
                  {t(
                    "Vecindad horizontal (km)",
                    "Horizontal neighborhood (km)",
                  )}
                  <input
                    type="number"
                    min="0.1"
                    max="200"
                    step="0.1"
                    value={clusterEps}
                    onChange={(e) => setClusterEps(e.target.value)}
                    required
                  />
                </label>
                <label>
                  {t("Tolerancia vertical (km)", "Vertical tolerance (km)")}
                  <input
                    type="number"
                    min="0.1"
                    max="100"
                    step="0.1"
                    value={clusterDepth}
                    onChange={(e) => setClusterDepth(e.target.value)}
                    required
                  />
                </label>
                <label>
                  {t(
                    "Mínimo de observaciones locales",
                    "Minimum local observations",
                  )}
                  <input
                    type="number"
                    min="2"
                    max="100"
                    step="1"
                    value={clusterMinimum}
                    onChange={(e) => setClusterMinimum(e.target.value)}
                    required
                  />
                </label>
                <button disabled={adminBusy}>
                  {t("Guardar parámetros DBSCAN", "Save DBSCAN parameters")}
                </button>
              </form>
            )}
            <p role="status">{adminMessage}</p>
            <GeminiSettings
              english={english}
              token={token}
              onChange={() => setProviderVersion((v) => v + 1)}
            />
          </section>
        )}
        <footer>
          <span>
            SENTINEL ·{" "}
            {t(
              "Inteligencia sísmica y riesgo civil",
              "Seismic intelligence & civil risk",
            )}
          </span>
          <span>
            IGC / USGS · {t("Datos observacionales", "Observational data")}
          </span>
        </footer>
      </div>
    </main>
  );
}
