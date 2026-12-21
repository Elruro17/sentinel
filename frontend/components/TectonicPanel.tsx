"use client";
import { useState, useEffect, useCallback } from "react";

type Profile = {
  region: string;
  plane_residual_km: number;
  omori_c_days: number;
  omori_p: number;
  friction_coefficient: number;
  moment_weighting: boolean;
};
type Provider = {
  id: string;
  name: string;
  kind: string;
  status: string;
  url: string;
  reference_frame: string;
};
type Snapshot = {
  provider: string;
  reference_frame: string;
  fetched_at: string;
  stations?: { id: string; velocity_enu_mm_year: number[] }[];
  relative_to_panama_mm_year?: Record<string, number[]>;
};
type Analysis = {
  omori: {
    status: string;
    sample_count?: number;
    expected_count_after_window?: number;
    horizon_days?: number;
  };
  coulomb: {
    status: string;
    hypotheses: { id: string; delta_coulomb_mpa: number }[];
  };
  catalog_count: number;
};
export default function TectonicPanel({
  english,
  token,
  onChange,
}: {
  english: boolean;
  token: string;
  onChange: () => void;
}) {
  const t = (es: string, en: string) => (english ? en : es);
  const [profile, setProfile] = useState<Profile | null>(null),
    [draft, setDraft] = useState<Profile | null>(null),
    [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [providers, setProviders] = useState<Provider[]>([]),
    [snapshots, setSnapshots] = useState<Snapshot[]>([]),
    [provider, setProvider] = useState("unr_midas");
  const [modelLatitude, setModelLatitude] = useState(7.8),
    [modelLongitude, setModelLongitude] = useState(-80.5);
  const [series, setSeries] = useState<{
      projected_displacement_mm?: number;
      reference_frame?: string;
    } | null>(null),
    [message, setMessage] = useState(""),
    [busy, setBusy] = useState(false);
  const [inputKind, setInputKind] = useState("sequence"),
    [input, setInput] = useState("");
  const load = useCallback(async () => {
    try {
      const responses = await Promise.all(
        [
          "/api/tectonics/profile",
          "/api/tectonics/analysis",
          "/api/geodesy/sources",
          "/api/geodesy",
        ].map((u) => fetch(u)),
      );
      if (responses.some((r) => !r.ok)) throw Error();
      const [p, a, s, g] = await Promise.all(responses.map((r) => r.json()));
      setProfile(p);
      setDraft(p);
      setAnalysis(a);
      setProviders(s.providers);
      setSnapshots(g.snapshots);
      setSeries(g.series);
    } catch {
      setMessage(
        english
          ? "Analysis unavailable; existing observations remain available."
          : "Análisis no disponible; las observaciones siguen disponibles.",
      );
    }
  }, [english]);
  useEffect(() => {
    load();
  }, [load]);
  async function write(path: string, body: unknown, method = "PUT") {
    setBusy(true);
    setMessage("");
    try {
      const r = await fetch(path, {
        method,
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(body),
      });
      const data = await r.json();
      if (!r.ok)
        throw Error(
          typeof data.detail === "string"
            ? data.detail
            : t(
                "Revisa los datos, fechas, unidades y vectores.",
                "Check data, dates, units and vectors.",
              ),
        );
      await load();
      onChange();
      setMessage(t("Actualización completada.", "Update complete."));
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Error");
    } finally {
      setBusy(false);
    }
  }
  const status = (s: string) =>
    ({
      sequence_not_configured: t(
        "Define una secuencia para evaluar el decaimiento.",
        "Define a sequence to evaluate decay.",
      ),
      insufficient_sequence: t(
        "La secuencia no tiene suficientes observaciones.",
        "The sequence lacks enough observations.",
      ),
      mainshock_not_in_catalog: t(
        "El evento principal no está en la fuente activa.",
        "Mainshock is absent from the active source.",
      ),
      window_before_mainshock: t(
        "La ventana precede al evento principal.",
        "Window precedes the mainshock.",
      ),
      observation_window_in_future: t(
        "La ventana incluye fechas futuras.",
        "Window includes future dates.",
      ),
      conditional_scenario: t(
        "Escenario Omori condicional; sin validación prospectiva.",
        "Conditional Omori scenario; no prospective validation.",
      ),
    })[s] || s;
  return (
    <section
      className="tectonic-panel"
      aria-label={t(
        "Análisis tectónico y geodesia",
        "Tectonic analysis and geodesy",
      )}
    >
      <div className="eyebrow">TECTONICS / GEODESY</div>
      <h3>
        {t(
          "Geometría, movimiento y escenarios.",
          "Geometry, motion and scenarios.",
        )}
      </h3>
      <p>
        {t(
          "Las observaciones, los modelos de placas y los escenarios se muestran con su procedencia. El sonar es una analogía visual; no hay inversión de tiempos de viaje.",
          "Observations, plate models and scenarios retain their provenance. Sonar is a visual analogy; no travel-time inversion is performed.",
        )}
      </p>
      <div className="tectonic-grid">
        <article>
          <strong>Omori</strong>
          <p>{analysis ? status(analysis.omori.status) : "…"}</p>
          {analysis?.omori.expected_count_after_window !== undefined && (
            <p>
              {t("Conteo esperado", "Expected count")}:{" "}
              {analysis.omori.expected_count_after_window.toFixed(2)} /{" "}
              {analysis.omori.horizon_days}{" "}
              {t("días después de la ventana", "days after the window")}
            </p>
          )}
        </article>
        <article>
          <strong>Coulomb</strong>
          <p>
            {analysis?.coulomb.status === "supplied_stress_scenario"
              ? t(
                  "Escenario con tensores aportados.",
                  "Scenario with supplied tensors.",
                )
              : t(
                  "Faltan tensores de esfuerzo, geometría receptora y sentido de deslizamiento.",
                  "Stress tensors, receiver geometry and slip direction are missing.",
                )}
          </p>
          <p>
            {analysis?.coulomb.hypotheses.length || 0} / 20{" "}
            {t(
              "candidatos exploratorios; no puntos de alto riesgo",
              "exploratory candidates; not high-risk points",
            )}
          </p>
        </article>
        <article>
          <strong>{t("Asperezas y agente", "Asperities and agent")}</strong>
          <p>
            {t(
              "La detección de parches trabados requiere inversión de acoplamiento y deslizamiento. El agente analítico local está disponible abajo; la IA conversacional requiere conectar un proveedor.",
              "Locked-patch detection requires coupling and slip inversion. The local analytical agent is available below; conversational AI requires a connected provider.",
            )}
          </p>
        </article>
      </div>
      <label>
        {t("Explorar fuente geodésica", "Explore geodetic source")}
        <select value={provider} onChange={(e) => setProvider(e.target.value)}>
          {providers.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </label>
      {providers
        .filter((p) => p.id === provider)
        .map((p) => (
          <article key={p.id}>
            <strong>{p.name}</strong>
            <p>
              {p.reference_frame === "requires_solution_processing"
                ? t(
                    "Marco pendiente de solución GNSS",
                    "Frame pending GNSS solution",
                  )
                : p.reference_frame === "explicit_per_import"
                  ? t("Marco definido al importar", "Frame defined on import")
                  : p.reference_frame}{" "}
              ·{" "}
              {p.status === "adapter_ready"
                ? t("Adaptador disponible", "Adapter available")
                : t(
                    "Requiere autenticación y procesamiento GNSS; conexión pendiente.",
                    "Requires authentication and GNSS processing; connection pending.",
                  )}
            </p>
            {p.url && (
              <a href={p.url} target="_blank" rel="noopener noreferrer">
                {t("Documentación de la fuente", "Source documentation")} ↗
              </a>
            )}
            {snapshots
              .filter((s) => s.provider === p.id)
              .map((s) => (
                <div key={s.provider}>
                  <p>
                    {t("Importado", "Imported")}: {s.fetched_at} ·{" "}
                    {s.reference_frame}
                  </p>
                  {s.stations && (
                    <p>
                      {s.stations.length}{" "}
                      {t(
                        "estaciones regionales · E/N/U en mm/año",
                        "regional stations · E/N/U in mm/year",
                      )}
                      :{" "}
                      {s.stations
                        .slice(0, 4)
                        .map(
                          (v) =>
                            `${v.id} (${v.velocity_enu_mm_year.map((x) => x.toFixed(2)).join(", ")})`,
                        )
                        .join("; ")}
                    </p>
                  )}
                  {s.relative_to_panama_mm_year &&
                    Object.entries(s.relative_to_panama_mm_year).map(
                      ([plate, v]) => (
                        <p key={plate}>
                          {plate} → Panamá:{" "}
                          {v.map((x) => x.toFixed(2)).join(" / ")} mm/
                          {t("año", "year")} (E/N/U)
                        </p>
                      ),
                    )}
                </div>
              ))}
            {!snapshots.some((s) => s.provider === p.id) && (
              <p>
                {t(
                  "Sin observaciones importadas de esta fuente.",
                  "No observations imported from this source.",
                )}
              </p>
            )}
            {token && ["unr_midas", "gsrm_euler"].includes(p.id) && (
              <div>
                {p.id === "gsrm_euler" && (
                  <div className="tectonic-grid">
                    <label>
                      {t(
                        "Latitud del punto de estudio",
                        "Study point latitude",
                      )}
                      <input
                        type="number"
                        min="-90"
                        max="90"
                        step="0.01"
                        value={modelLatitude}
                        onChange={(e) =>
                          setModelLatitude(Number(e.target.value))
                        }
                      />
                    </label>
                    <label>
                      {t(
                        "Longitud del punto de estudio",
                        "Study point longitude",
                      )}
                      <input
                        type="number"
                        min="-180"
                        max="180"
                        step="0.01"
                        value={modelLongitude}
                        onChange={(e) =>
                          setModelLongitude(Number(e.target.value))
                        }
                      />
                    </label>
                  </div>
                )}
                <button
                  disabled={busy}
                  onClick={() =>
                    write(
                      "/api/admin/geodesy/providers/sync",
                      {
                        provider: p.id,
                        latitude: modelLatitude,
                        longitude: modelLongitude,
                      },
                      "POST",
                    )
                  }
                >
                  {t("Importar fuente · Admin", "Import source · Admin")}
                </button>
              </div>
            )}
          </article>
        ))}
      {series?.projected_displacement_mm !== undefined && (
        <p>
          {t(
            "Desplazamiento relativo proyectado",
            "Projected relative displacement",
          )}
          : {series.projected_displacement_mm.toFixed(2)} mm ·{" "}
          {series.reference_frame}
        </p>
      )}
      <p>
        {t(
          "IGS20 e IGS08 se mantienen separados. Las velocidades de estaciones y el modelo rígido de placas no representan por sí solos deformación elástica acumulada.",
          "IGS20 and IGS08 remain separate. Station velocities and rigid plate models alone do not establish accumulated elastic strain.",
        )}
      </p>
      {token && draft && (
        <details>
          <summary>
            {t("Parámetros e insumos · Admin", "Parameters and inputs · Admin")}
          </summary>
          <div className="tectonic-grid">
            {(
              [
                "plane_residual_km",
                "omori_c_days",
                "omori_p",
                "friction_coefficient",
              ] as const
            ).map((k) => (
              <label key={k}>
                {
                  {
                    plane_residual_km: t(
                      "Residual PCA/RANSAC (km)",
                      "PCA/RANSAC residual (km)",
                    ),
                    omori_c_days: "Omori c (days)",
                    omori_p: "Omori p",
                    friction_coefficient: t(
                      "Coeficiente de fricción",
                      "Friction coefficient",
                    ),
                  }[k]
                }
                <input
                  type="number"
                  step="0.01"
                  value={draft[k]}
                  onChange={(e) =>
                    setDraft({ ...draft, [k]: Number(e.target.value) })
                  }
                />
              </label>
            ))}
          </div>
          <label>
            <input
              type="checkbox"
              checked={draft.moment_weighting}
              onChange={(e) =>
                setDraft({ ...draft, moment_weighting: e.target.checked })
              }
            />
            {t(
              "Ponderar vóxeles por momento Mw conocido (N·m)",
              "Weight voxels by known Mw moment (N·m)",
            )}
          </label>
          <button
            disabled={busy}
            onClick={() => write("/api/admin/tectonics/profile", draft)}
          >
            {t("Guardar perfil", "Save profile")}
          </button>
          <label>
            {t(
              "Importar insumos validados (JSON)",
              "Import validated inputs (JSON)",
            )}
            <select
              value={inputKind}
              onChange={(e) => setInputKind(e.target.value)}
            >
              <option value="sequence">
                {t("Secuencia Omori", "Omori sequence")}
              </option>
              <option value="stress">
                {t("Tensores Coulomb", "Coulomb tensors")}
              </option>
              <option value="series">
                {t("Series geodésicas", "Geodetic series")}
              </option>
            </select>
            <textarea
              rows={8}
              value={input}
              onChange={(e) => setInput(e.target.value)}
            />
          </label>
          <button
            disabled={busy || !input.trim()}
            onClick={() => {
              try {
                write(
                  inputKind === "series"
                    ? "/api/admin/geodesy/series"
                    : `/api/admin/tectonics/${inputKind}`,
                  JSON.parse(input),
                );
              } catch {
                setMessage(t("JSON inválido.", "Invalid JSON."));
              }
            }}
          >
            {t("Validar e importar", "Validate and import")}
          </button>
        </details>
      )}
      {profile && (
        <small>
          {t("Perfil activo", "Active profile")}: PA · c={profile.omori_c_days}{" "}
          {t("días", "days")} · p={profile.omori_p} · μ=
          {profile.friction_coefficient} · PCA {profile.plane_residual_km} km
        </small>
      )}
      {message && <p role="status">{message}</p>}
    </section>
  );
}
