"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import type { ClusterGroup } from "./ClusteringPanel";
import type { Event } from "./SeismicMap";
import type { AgentOption } from "./AgentPanel";
import TerrainCanvas from "./TerrainCanvas";
import {useFrameState} from "../lib/useFrameState";
import SurfaceGeography from "./SurfaceGeography";
import {loadTerrain, geographicToLocal, terrainDepth, type TerrainMesh} from "../lib/terrainMesh";
import {referenceScale, magnitudeColor, MAGNITUDE_COLORS, dragElevation} from "../lib/subsurfaceCamera";
type Vec = [number, number, number];
type Plane = {
  group_id: string;
  number: number;
  color: string;
  status: string;
  corners?: Vec[];
  strike_deg?: number | null;
  dip_deg?: number;
  inlier_count?: number;
  sample_count?: number;
  rms_km?: number;
  extent_km?: number[];
  constant_depth?: boolean;
};
type LayerMesh = {
  group_id: string;
  number: number;
  color: string;
  status: string;
  vertices: Vec[];
  triangles: number[][];
  ambiguous_observations: number;
  supported_event_count?: number;
  unsupported_event_count?: number;
  horizontal_limit_km?: number;
  vertical_limit_km?: number;
  sheets?: {
    min_depth: number;
    max_depth: number;
    observations: number;
    triangles: number;
    status: string;
  }[];
};
export type Volume = {
  origin: { latitude: number; longitude: number };
  points: { id: string; position: Vec }[];
  voxels: {
    center: Vec;
    count: number;
    event_ids: string[];
    moment_nm?: number | null;
    moment_event_count?: number;
  }[];
  voxel_weight?: string;
  moment_coverage?: {
    eligible_events: number;
    total_events: number;
    unknown_or_non_mw: number;
  };
  planes: Plane[];
  voxel_size_km: number;
  layer_meshes: LayerMesh[];
};
export default function SubsurfaceView({
  volume,
  events,
  selectedGroupId,
  selected,
  onSelect,
  onClearSelection,
  english,
  groups,
  onGroupSelect,
  agents,
  agentId,
  onAgentSelect,
  onModel,
}: {
  agents: AgentOption[];
  agentId: string;
  onAgentSelect: (id: string) => void;
  onModel: (ids: string[]) => Promise<{ model: string; run_id: string }>;
  groups: ClusterGroup[];
  onGroupSelect: (id: string | null) => void;
  volume: Volume | null;
  events: Event[];
  selectedGroupId: string | null;
  selected: Event | null;
  onSelect: (e: Event) => void;
  onClearSelection: () => void;
  english: boolean;
}) {
  const t = (es: string, en: string) => (english ? en : es);
  const [yaw, setYaw] = useFrameState(-25),
    [tilt, setTilt] = useFrameState(25),
    [exaggeration, setExaggeration] = useState(1),
    [zoom, setZoom] = useFrameState(1),
    [mode, setMode] = useState("points"),
    [showPlanes, setShowPlanes] = useState(true),
    [slice, setSlice] = useState(800);
  const [modelBusy, setModelBusy] = useState(false);
  const [modelError, setModelError] = useState("");
  const [modelRun, setModelRun] = useState<{
    model: string;
    run_id: string;
  } | null>(null);
  const [modeled, setModeled] = useState(false);
  const [surfaceMap, setSurfaceMap] = useState(true);
  const [showTerrain,setShowTerrain]=useState(true),[terrain,setTerrain]=useState<TerrainMesh|null>(null),[terrainStatus,setTerrainStatus]=useState("loading"),[colorMode,setColorMode]=useState("magnitude");
  const [publishedFault,setPublishedFault]=useState<{event_id:string;source:string;properties:Record<string,string>;patches:{id:string;corners_lon_lat_depth_km:Vec[];slip_m:number;rake_deg:number}[]}|null>(null);
  const [showPublishedFault,setShowPublishedFault]=useState(true);
  useEffect(()=>{const c=new AbortController();const read=()=>fetch('/api/physical/fault-model',{signal:c.signal}).then(r=>r.ok?r.json():null).then(d=>{if(d?.patches)setPublishedFault(d);}).catch(()=>{});read();const timer=setInterval(read,60000);return()=>{c.abort();clearInterval(timer);};},[]);
  const [pan, setPan] = useFrameState<[number, number]>([0, 0]);
  const [focusElevation, setFocusElevation] = useFrameState<number | null>(null);
  const [interaction, setInteraction] = useState("pan");
  const [bands, setBands] = useState([true, true, true]);
  const [limits, setLimits] = useState([15, 30]);
  const [hiddenGroups, setHiddenGroups] = useState<string[]>([]);
  const depthVisible = (d: number) =>
    bands[d <= limits[0] ? 0 : d <= limits[1] ? 1 : 2] && d <= slice;
  const drag = useRef<{
    x: number;
    y: number;
    yaw: number;
    tilt: number;
    pan: [number, number];
    elevation: number;
    eventId?: string;
    moved: boolean;
  } | null>(null);
  useEffect(() => {
    setPan([0, 0]);
    setFocusElevation(null);
    setZoom(1);
  }, [selectedGroupId]);
  const records = useMemo(
    () => new Map(events.map((e) => [e.id, e])),
    [events],
  );
  const points = useMemo(() => (volume?.points || []).filter(
    (p) =>
      (!selectedGroupId || records.get(p.id)?.cluster_id === selectedGroupId) &&
      !hiddenGroups.includes(records.get(p.id)?.cluster_id || "noise"),
  ), [volume, selectedGroupId, records, hiddenGroups]);
  const visible = useMemo(() => points.filter((p) => depthVisible(p.position[2])), [points, bands, limits, slice]);
  const bounds = useMemo(() => {
    const ps = points.map((p) => p.position);
    if (!ps.length) ps.push([0, 0, 0]);
    const low = [0, 1, 2].map((i) =>
      Math.min(...ps.map((p) => p[i]), i === 2 ? 0 : Infinity),
    );
    const high = [0, 1, 2].map((i) =>
      Math.max(...ps.map((p) => p[i]), i === 2 ? 1 : -Infinity),
    );
    for (const i of [0, 1]) {
      low[i] -= 30;
      high[i] += 30;
    }
    return { low, high, center: low.map((v, i) => (v + high[i]) / 2) };
  }, [volume, selectedGroupId, records, hiddenGroups]); // Camera remains stable when adjusting the depth slice.
  const yr = (yaw * Math.PI) / 180,
    tr = (tilt * Math.PI) / 180;
  const span = Math.max(
    10,
    bounds.high[0] - bounds.low[0],
    bounds.high[1] - bounds.low[1],
    bounds.high[2] - bounds.low[2],
  );
  const elevation = focusElevation ?? Math.max(-50, Math.min(30, -bounds.center[2]));
  const scale = referenceScale(bounds.low,bounds.high) * zoom;
  const eventColor=(e:Event)=>colorMode === "magnitude" ? magnitudeColor(e.magnitude) : colorMode === "depth" ? (e.depth<=15?"#67caff":e.depth<=30?"#ffdf68":"#c88bff") : e.cluster_color;
  const highlighted=selected && visible.some(p=>p.id===selected.id) ? selected : null;
  useEffect(()=>{
    if(!volume || !points.length || !surfaceMap || !showTerrain){setTerrain(null);setTerrainStatus("off");return;}
    const controller=new AbortController();setTerrainStatus("loading");
    // Resolve the visible geographic footprint, rather than stretching a national mesh at high zoom.
    const halfX=(bounds.high[0]-bounds.low[0]) / zoom * .75;
    const halfY=(bounds.high[1]-bounds.low[1]) / zoom * .75;
    const east=bounds.center[0]+pan[0],north=bounds.center[1]+pan[1];
    const timer=setTimeout(()=>loadTerrain(volume.origin,[east-halfX,north-halfY,0],[east+halfX,north+halfY,0],controller.signal).then(mesh=>{if(!controller.signal.aborted){setTerrain(mesh);setTerrainStatus("ready");}}).catch(()=>{if(!controller.signal.aborted)setTerrainStatus("error");}),350);
    return()=>{clearTimeout(timer);controller.abort();};
  },[volume?.origin.latitude,volume?.origin.longitude,bounds.low[0],bounds.low[1],bounds.high[0],bounds.high[1],surfaceMap,showTerrain,zoom,pan[0],pan[1]]);
  const project = useMemo(() => {
    const cy=Math.cos(yr),sy=Math.sin(yr),ct=Math.cos(tr),st=Math.sin(tr);
    return (p: Vec) => {
    const x = p[0] - bounds.center[0] - pan[0],
      n = p[1] - bounds.center[1] - pan[1],
      d = (p[2] + elevation) * exaggeration;
    const a = x * cy - n * sy,
      b = x * sy + n * cy;
    return [
      440 + a * scale,
      250 + (d * ct - b * st) * scale,
      b * ct + d * st,
    ];
    };
  },[yr,tr,bounds,pan,elevation,exaggeration,scale]);
  const poly = (ps: Vec[]) =>
    ps.map((p) => project(p).slice(0, 2).join(",")).join(" ");
  const planes = (volume?.planes || []).filter(
    (p) =>
      (!selectedGroupId || p.group_id === selectedGroupId) &&
      !hiddenGroups.includes(p.group_id),
  );
  const pointIds=useMemo(()=>new Set(points.map(p=>p.id)),[points]);
  const voxels = useMemo(() => (volume?.voxels || []).filter(
    (v) =>
      depthVisible(v.center[2]) &&
      v.event_ids.some((id) => pointIds.has(id)),
  ),[volume,pointIds,bands,limits,slice]);
  const maxVoxelMoment=useMemo(()=>Math.max(1,...voxels.map(v=>v.moment_nm||0)),[voxels]);
  const meshes = useMemo(() => (volume?.layer_meshes || []).filter(
    (m) =>
      (!selectedGroupId || m.group_id === selectedGroupId) &&
      !hiddenGroups.includes(m.group_id),
  ),[volume,selectedGroupId,hiddenGroups]);
  const meshTriangles = useMemo(() => meshes
    .flatMap((m) =>
      m.triangles.map((indices) => ({
        color: m.color,
        group: m.number,
        points: indices.map((i) => m.vertices[i]),
      })),
    )
    .filter((triangle) => triangle.points.every((p) => depthVisible(p[2]))),[meshes,bands,limits,slice]);
  const faultFaces=useMemo(()=>{
    if(!publishedFault || !volume)return [];
    const maxSlip=Math.max(.01,...publishedFault.patches.map(p=>p.slip_m));
    return publishedFault.patches.map(p=>({...p,vertices:p.corners_lon_lat_depth_km.map(([lon,lat,depth])=>[...geographicToLocal(lon,lat,volume.origin),depth] as Vec),color:`hsl(${48-Math.min(1,p.slip_m/maxSlip)*35} 90% ${75-Math.min(1,p.slip_m/maxSlip)*30}%)`}));
  },[publishedFault,volume?.origin.latitude,volume?.origin.longitude]);
  const statuses: Record<string, string> = {
    insufficient_support: t(
      "Se requieren 3 ubicaciones compatibles",
      "Three compatible locations required",
    ),
    unsupported_edges: t(
      "Separación mayor que las tolerancias",
      "Edges exceed distance tolerances",
    ),
    insufficient_points: t(
      "Mínimo 6 puntos para estimar plano",
      "At least 6 points needed",
    ),
    weak_consensus: t("Consenso insuficiente", "Insufficient consensus"),
    degenerate_geometry: t(
      "Geometría lineal o coincidente",
      "Linear or coincident geometry",
    ),
    diffuse_geometry: t("Nube demasiado dispersa", "Cloud too diffuse"),
  };
  return (
    <section
      className="subsurface-panel"
      aria-label={t("Modelado subsuperficial 3D", "3D subsurface modeling")}
    >
      <div className="cluster-heading">
        <div>
          <div className="eyebrow">SUBSURFACE / 3D</div>
          <h3>
            {t(
              "La actividad, bajo la superficie.",
              "Activity beneath the surface.",
            )}
          </h3>
          <p>
            {t(
              "Arrastra para desplazar; cambia a Rotar para girar. El recuadro ámbar permite navegar.",
              "Drag to pan; switch to Rotate to turn. Drag the amber locator to navigate.",
            )}
          </p>
        </div>
        <span className="subsurface-count">
          {visible.length} / {points.length} {t("hipocentros", "hypocenters")}
        </span>
      </div>
      <div className="agent-model-choice">
        {agents.length > 1 ? (
          <label>
            {t("Agente para modelado", "Modeling agent")}{" "}
            <select
              value={agentId}
              onChange={(e) => {
                onAgentSelect(e.target.value);
                setModeled(false);
              }}
              disabled={modelBusy}
            >
              {agents.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.label} · {a.model}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <span>
            {t("Modelado con", "Modeling with")} {agents[0]?.label} ·{" "}
            {agents[0]?.mode !== "local"
              ? agents[0].model
              : t("motor local", "local engine")}
          </span>
        )}
      </div>
      <p role="status">{modelError}</p>
      {modelRun && (
        <p>
          {t("Última ejecución", "Last run")}: {modelRun.model} ·{" "}
          <a
            href={`/api/agent/runs/${modelRun.run_id}`}
            target="_blank"
            rel="noopener noreferrer"
          >
            {t("Informe del modelado", "Modeling report")}
          </a>
        </p>
      )}
      <div className="volume-controls">
        <button
          className="model-layers"
          disabled={!visible.length || modelBusy}
          aria-pressed={modeled}
          onClick={async () => {
            if (modeled) {
              setModeled(false);
              return;
            }
            setModelBusy(true);
            setModelError("");
            try {
              const result = await onModel(visible.map((p) => p.id));
              setModelRun(result);
              setModeled(true);
              setShowPlanes(false);
            } catch (error) {
              setModelError(
                error instanceof Error
                  ? error.message
                  : t("No se pudo modelar", "Modeling failed"),
              );
            } finally {
              setModelBusy(false);
            }
          }}
        >
          {modelBusy
            ? t("Agente modelando…", "Agent modeling…")
            : modeled
              ? t("Ocultar modelado", "Hide modeling")
              : t("Modelar capas", "Model layers")}
        </button>
        <label className="check">
          <input
            type="checkbox"
            checked={surfaceMap}
            onChange={(e) => setSurfaceMap(e.target.checked)}
          />
          {t("Mapa en superficie", "Surface map")}
        </label>
        {publishedFault && <label className="check"><input type="checkbox" checked={showPublishedFault} onChange={e=>setShowPublishedFault(e.target.checked)} />{t("Ruptura USGS publicada", "Published USGS rupture")}</label>}
        <label className="check"><input type="checkbox" checked={showTerrain} onChange={e=>setShowTerrain(e.target.checked)} />{t("Relieve DEM en 3D", "3D DEM terrain")}</label>
        <label>{t("Color de los sismos", "Earthquake colors")}<select value={colorMode} onChange={e=>setColorMode(e.target.value)}><option value="magnitude">{t("Magnitud", "Magnitude")}</option><option value="depth">{t("Profundidad", "Depth")}</option><option value="group">{t("Grupo", "Group")}</option></select></label>
        <label>
          {t("Enfocar grupo", "Focus group")}
          <select
            value={selectedGroupId || ""}
            onChange={(e) => onGroupSelect(e.target.value || null)}
          >
            <option value="">{t("Todos los eventos", "All events")}</option>
            {groups.map((g) => (
              <option key={g.id} value={g.id}>
                {t("Grupo", "Group")} {g.number} · {g.count} · {g.min_depth}–
                {g.max_depth} km
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("Representación", "Display")}
          <select value={mode} onChange={(e) => setMode(e.target.value)}>
            <option value="points">
              {t("Hipocentros y conexiones", "Hypocenters and stems")}
            </option>
            <option value="voxels">
              {t("Vóxeles de 1 km³", "1 km³ voxels")}
            </option>
          </select>
        </label>
        <label>
          {t("Escala vertical", "Vertical scale")}
          <select
            value={exaggeration}
            onChange={(e) => setExaggeration(Number(e.target.value))}
          >
            {[1, 2, 5, 8].map((v) => (
              <option key={v} value={v}>
                ×{v}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("Corte hasta profundidad (km)", "Depth slice limit (km)")}
          <input
            type="number"
            min="-10"
            max="800"
            value={slice}
            onChange={(e) =>
              setSlice(Math.max(-10, Math.min(800, Number(e.target.value))))
            }
          />
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={showPlanes}
            onChange={(e) => setShowPlanes(e.target.checked)}
          />
          {t("Planos candidatos", "Candidate planes")}
        </label>
        <button
          onClick={() => {
            setYaw(-25);
            setTilt(25);
            setZoom(1);
            setPan([0, 0]);
    setFocusElevation(null);
            setExaggeration(1);
            setSlice(800);
          }}
        >
          {t("Restablecer vista", "Reset view")}
        </button>
      </div>
      <fieldset className="depth-bands">
        <legend>
          {t(
            "Intervalos de profundidad · filtros de vista",
            "Depth intervals · display filters",
          )}
        </legend>
        {[
          t("Superficial", "Shallow"),
          t("Transición", "Transition"),
          t("Profunda", "Deep"),
        ].map((name, i) => (
          <label key={name}>
            <input
              type="checkbox"
              checked={bands[i]}
              onChange={(e) =>
                setBands(bands.map((v, j) => (j === i ? e.target.checked : v)))
              }
            />
            {name}{" "}
            {i === 0
              ? `≤ ${limits[0]}`
              : i === 1
                ? `${limits[0]}–${limits[1]}`
                : `> ${limits[1]}`}{" "}
            km
          </label>
        ))}
        <label>
          {t("Primer límite (km)", "First boundary (km)")}
          <input
            type="number"
            min="0"
            max={limits[1] - 0.1}
            step="0.1"
            value={limits[0]}
            onChange={(e) =>
              setLimits([
                Math.max(0, Math.min(limits[1] - 0.1, Number(e.target.value))),
                limits[1],
              ])
            }
          />
        </label>
        <label>
          {t("Segundo límite (km)", "Second boundary (km)")}
          <input
            type="number"
            min={limits[0] + 0.1}
            max="800"
            step="0.1"
            value={limits[1]}
            onChange={(e) =>
              setLimits([
                limits[0],
                Math.max(
                  limits[0] + 0.1,
                  Math.min(800, Number(e.target.value)),
                ),
              ])
            }
          />
        </label>
        <button
          onClick={() => {
            setLimits([15, 30]);
            setBands([true, true, true]);
            setHiddenGroups([]);
          }}
        >
          {t("Restablecer filtros", "Reset filters")}
        </button>
        <small>
          {t(
            "Valores iniciales del proyecto: 15/30 km. Son bandas de exploración, no límites geológicos comprobados. No modifican el modelo Admin.",
            "Project defaults: 15/30 km. Exploration bands, not confirmed geological boundaries. Administrator model parameters are unchanged.",
          )}
        </small>
      </fieldset>
      <fieldset className="depth-bands">
        <legend>{t("Mostrar grupos", "Show groups")}</legend>
        {[
          ...groups.map((g) => ({
            id: g.id,
            label: `${t("Grupo", "Group")} ${g.number} · ${g.count}`,
          })),
          { id: "noise", label: t("Sin grupo", "Ungrouped") },
        ].map((g) => (
          <label key={g.id}>
            <input
              type="checkbox"
              checked={!hiddenGroups.includes(g.id)}
              onChange={(e) =>
                setHiddenGroups(
                  e.target.checked
                    ? hiddenGroups.filter((id) => id !== g.id)
                    : [...hiddenGroups, g.id],
                )
              }
            />
            {g.label}
          </label>
        ))}
      </fieldset>
      <div className="subsurface-legend">
        {colorMode === "magnitude" ? <><b>{t("Magnitud reportada", "Reported magnitude")}</b>{["M < 3", "3 ≤ M < 4", "4 ≤ M < 5", "5 ≤ M < 6", "M ≥ 6"].map((label,i)=><span key={label}><i style={{background:MAGNITUDE_COLORS[i]}} />{label}</span>)}<small>{t("No es intensidad sentida", "Not felt intensity")}</small></> : <b>{t(colorMode === "depth" ? "Color por profundidad" : "Color por grupo",colorMode === "depth" ? "Color by depth" : "Color by group")}</b>}
      </div>
      <p className="terrain-status" role="status">{surfaceMap && showTerrain ? terrainStatus === "ready" && terrain ? t(`Relieve DEM real · 0–${Math.round(terrain.maxElevation)} m muestreados · malla de visualización ≈${terrain.spacingKm.toFixed(1)} km · escala vertical ×${exaggeration} · mar = 0 m`, `Real DEM terrain · 0–${Math.round(terrain.maxElevation)} m sampled · display mesh ≈${terrain.spacingKm.toFixed(1)} km · vertical scale ×${exaggeration} · sea = 0 m`) : terrainStatus === "error" ? t("No se pudo cargar DEM; el contorno plano es solo referencia. Reintenta desactivando y activando relieve.", "DEM unavailable; the flat outline is a reference only. Toggle terrain to retry.") : t("Cargando elevaciones DEM…", "Loading DEM elevations…") : t("Relieve oculto", "Terrain hidden")}</p>
      {publishedFault && <p className="terrain-status">{t("Modelo físico publicado", "Published physical model")}: USGS {publishedFault.event_id} · {publishedFault.patches.length} {t("subfallas", "subfaults")} · {t("rumbo", "strike")} {publishedFault.properties['model-strike']}° · {t("buzamiento", "dip")} {publishedFault.properties['model-dip']}°. {t("Color naranja = deslizamiento en metros; geometría completa independiente de grupos locales.", "Orange color = slip in meters; full geometry independent of local groups.")} <a href={publishedFault.source} target="_blank" rel="noopener noreferrer">{t("Fuente", "Source")}</a></p>}
      <div className="volume-stage">
        <aside className="vertical-navigation" aria-label={t("Altura de vista", "View elevation")}>
          <b>{t("Altura de vista", "View elevation")}</b>
          <span>+30 km</span>
          <input aria-label={t("Altura de vista (km)", "View elevation (km)")} type="range" min="-50" max="30" step=".5" value={elevation} onChange={e=>setFocusElevation(Number(e.target.value))} />
          <span>−50 km</span>
          <output>{elevation > 0 ? "+" : ""}{elevation.toFixed(1)} km</output>
          <small>{t("0 = nivel del mar", "0 = sea level")}</small>
          <button onClick={()=>setFocusElevation(0)}>{t("Superficie", "Surface")}</button>
          <button onClick={()=>{setPan([0,0]);setFocusElevation(null);}}>{t("Centrar", "Center")}</button>
        </aside>
        <svg
          viewBox="0 0 880 500"
          role="img"
          aria-label={t(
            "Nube de hipocentros en coordenadas 3D",
            "Hypocenter cloud in 3D coordinates",
          )}
          onPointerDown={(e) => {
            if (
              e.button !== 0 ||
              (e.target as Element).closest("[data-locator]")
            )
              return;
            const q = new DOMPoint(e.clientX, e.clientY).matrixTransform(
              e.currentTarget.getScreenCTM()!.inverse(),
            );
            drag.current = {
              x: q.x,
              y: q.y,
              yaw,
              tilt,
              pan,
              elevation,
              moved: false,
              eventId:
                (e.target as Element).closest("[data-event]")?.getAttribute("data-event") || undefined,
            };
            e.currentTarget.setPointerCapture(e.pointerId);
            e.preventDefault();
          }}
          onPointerMove={(e) => {
            if (!drag.current) return;
            const q = new DOMPoint(e.clientX, e.clientY).matrixTransform(
              e.currentTarget.getScreenCTM()!.inverse(),
            );
            const dx = q.x - drag.current.x,
              dy = q.y - drag.current.y;
            if (Math.hypot(dx, dy) > 3) drag.current.moved = true;
            if (interaction === "rotate") {
              setYaw(drag.current.yaw + dx * 0.4);
              setTilt(
                Math.max(-80, Math.min(80, drag.current.tilt + dy * 0.3)),
              );
            } else {
              const a = dx / scale;
              setPan([
                drag.current.pan[0] - a * Math.cos(yr),
                drag.current.pan[1] + a * Math.sin(yr),
              ]);
              setFocusElevation(dragElevation(drag.current.elevation,dy,scale,exaggeration,drag.current.tilt));
            }
          }}
          onPointerUp={(e) => {
            const hit = drag.current?.eventId;
            if (hit && !drag.current?.moved && records.has(hit))
              onSelect(records.get(hit)!);
            drag.current = null;
            if (e.currentTarget.hasPointerCapture(e.pointerId))
              e.currentTarget.releasePointerCapture(e.pointerId);
          }}
          onPointerCancel={() => {
            drag.current = null;
          }}
        >
          <defs>
            <clipPath id="volume-clip">
              <rect width="880" height="500" />
            </clipPath>
          </defs>
          <g clipPath="url(#volume-clip)">
            <polygon
              points={poly([
                [bounds.low[0], bounds.low[1], 0],
                [bounds.high[0], bounds.low[1], 0],
                [bounds.high[0], bounds.high[1], 0],
                [bounds.low[0], bounds.high[1], 0],
              ])}
              fill="#24454c"
              fillOpacity=".22"
              stroke="#557780"
              strokeDasharray="5 5"
            />
            {surfaceMap && volume && (
              <SurfaceGeography
                origin={volume.origin}
                project={project}
                frame={[
                  [bounds.low[0], bounds.low[1], 0],
                  [bounds.high[0], bounds.low[1], 0],
                  [bounds.high[0], bounds.high[1], 0],
                  [bounds.low[0], bounds.high[1], 0],
                ]}
                events={points.map((p) => records.get(p.id)!)}
                english={english}
                surfaceOnly
                outlineOnly={showTerrain && !!terrain}
              />
            )}
            {surfaceMap && showTerrain && terrain && <TerrainCanvas mesh={terrain} project={project} />}
            {showPublishedFault && faultFaces.map(p=><polygon key={p.id} data-published-fault="true" points={poly(p.vertices)} fill={p.color} fillOpacity=".55" stroke="#ffd391" strokeWidth=".4"><title>{`USGS ${p.id} · ${t("deslizamiento", "slip")} ${p.slip_m.toFixed(3)} m · rake ${p.rake_deg.toFixed(1)}°`}</title></polygon>)}
            {modeled &&
              meshTriangles
                .slice()
                .sort(
                  (a, b) =>
                    a.points.reduce((n, p) => n + project(p)[2], 0) -
                    b.points.reduce((n, p) => n + project(p)[2], 0),
                )
                .map((triangle, i) => (
                  <polygon
                    key={i}
                    data-layer-triangle="true"
                    points={poly(triangle.points)}
                    fill={triangle.color}
                    fillOpacity=".4"
                    stroke={triangle.color}
                    strokeOpacity=".65"
                    strokeWidth=".7"
                  >
                    <title>
                      {t(
                        "Capa interpolada del grupo",
                        "Interpolated group layer",
                      )}{" "}
                      {triangle.group}
                    </title>
                  </polygon>
                ))}
            {Array.from({ length: 6 }, (_, i) => {
              const depth = (bounds.high[2] * i) / 5;
              const a = project([bounds.low[0], bounds.low[1], depth]),
                b = project([bounds.high[0], bounds.low[1], depth]);
              return (
                <g key={i}>
                  <line
                    x1={a[0]}
                    y1={a[1]}
                    x2={b[0]}
                    y2={b[1]}
                    stroke="#304751"
                    strokeDasharray="3 6"
                  />
                  <text
                    x={a[0] - 8}
                    y={a[1]}
                    textAnchor="end"
                    opacity={
                      bounds.high[2] *
                        exaggeration *
                        scale *
                        Math.abs(Math.cos(tr)) >
                      90
                        ? 1
                        : 0
                    }
                    fill="#8ba8b5"
                    fontSize="11"
                  >
                    {depth.toFixed(0)} km
                  </text>
                </g>
              );
            })}
            {showPlanes &&
              planes
                .filter(
                  (p) =>
                    p.status === "candidate" &&
                    p.corners?.every((c) => depthVisible(c[2])),
                )
                .map((p) => (
                  <polygon
                    key={p.group_id}
                    points={poly(p.corners!)}
                    fill={p.color}
                    fillOpacity=".18"
                    stroke={p.color}
                    strokeDasharray="6 4"
                  >
                    <title>
                      {t("Plano candidato", "Candidate plane")} {p.number}
                    </title>
                  </polygon>
                ))}
            {mode === "points"
              ? visible.map((p) => {
                  const e = records.get(p.id)!;
                  const a = project([p.position[0], p.position[1], surfaceMap && showTerrain ? terrainDepth(terrain,p.position[0],p.position[1]) : 0]),
                    b = project(p.position);
                  return (
                    <line
                      key={p.id}
                      x1={a[0]}
                      y1={a[1]}
                      x2={b[0]}
                      y2={b[1]}
                      stroke={eventColor(e)}
                      strokeOpacity=".18"
                    />
                  );
                })
              : voxels.map((v, i) => {
                  const [x, y, z] = v.center;
                  const corners: Vec[] = [
                    [x - 0.5, y - 0.5, z - 0.5],
                    [x + 0.5, y - 0.5, z - 0.5],
                    [x + 0.5, y + 0.5, z - 0.5],
                    [x - 0.5, y + 0.5, z - 0.5],
                    [x - 0.5, y - 0.5, z + 0.5],
                    [x + 0.5, y - 0.5, z + 0.5],
                    [x + 0.5, y + 0.5, z + 0.5],
                    [x - 0.5, y + 0.5, z + 0.5],
                  ];
                  return (
                    <g key={i}>
                      {[
                        [0, 1, 2, 3],
                        [0, 1, 5, 4],
                        [1, 2, 6, 5],
                        [2, 3, 7, 6],
                        [3, 0, 4, 7],
                        [4, 5, 6, 7],
                      ].map((face, j) => (
                        <polygon
                          key={j}
                          points={poly(face.map((k) => corners[k]))}
                          fill={eventColor(records.get(v.event_ids.reduce((a,b)=>(records.get(a)?.magnitude ?? -10) >= (records.get(b)?.magnitude ?? -10) ? a : b))!)}
                          fillOpacity={
                            volume?.voxel_weight === "seismic_moment_nm"
                              ? v.moment_nm
                                ? 0.2 +
                                  (0.45 * Math.log1p(v.moment_nm)) /
                                    Math.log1p(
                                      maxVoxelMoment,
                                    )
                                : 0.05
                              : Math.min(0.65, 0.1 + v.count * 0.06)
                          }
                          stroke={eventColor(records.get(v.event_ids[0])!)}
                          strokeOpacity=".35"
                          strokeWidth=".5"
                        />
                      ))}
                      <title>
                        {v.count}{" "}
                        {t("observaciones / 1 km³", "observations / 1 km³")}
                        {v.moment_nm
                          ? ` · M₀ ${v.moment_nm.toExponential(3)} N·m (${v.moment_event_count} Mw)`
                          : t(
                              " · momento no disponible",
                              " · moment unavailable",
                            )}
                      </title>
                    </g>
                  );
                })}
            {visible
              .slice()
              .sort((a, b) => project(a.position)[2] - project(b.position)[2])
              .map((p) => {
                const e = records.get(p.id)!;
                const [x, y] = project(p.position);
                return (
                  <g key={p.id} data-event={p.id}>
                  <circle data-event={p.id} cx={x} cy={y} r="10" fill="transparent" pointerEvents="all" />
                  <circle
                    data-event={p.id}
                    cx={x}
                    cy={y}
                    r={
                      modeled
                        ? Math.max(3, e.magnitude * .9)
                        : mode === "voxels"
                          ? 3
                          : Math.max(3, e.magnitude * 1.7)
                    }
                    fill={eventColor(e)}
                    stroke={selected?.id === e.id ? "white" : "#0c1b23"}
                    strokeWidth={selected?.id === e.id ? 3 : 1}
                    opacity={1}
                    tabIndex={0}
                    role="button"
                    aria-label={`${e.place} M ${e.magnitude}, ${e.depth} km`}
                    onClick={() => onSelect(e)}
                    onKeyDown={(ev) => {
                      if (ev.key === "Enter" || ev.key === " ") {
                        ev.preventDefault();
                        onSelect(e);
                      }
                    }}
                  >
                    <title>
                      {e.place} · M {e.magnitude} · {e.depth} km
                    </title>
                  </circle>
                  </g>
                );
              })}
          </g>
          {[
            { label: t("Este", "East"), v: [1, 0, 0] },
            { label: t("Norte", "North"), v: [0, 1, 0] },
            { label: t("Profundidad", "Depth"), v: [0, 0, 1] },
          ].map(({ label, v }) => {
            const a = v[0] * Math.cos(yr) - v[1] * Math.sin(yr),
              b = v[0] * Math.sin(yr) + v[1] * Math.cos(yr);
            const x = 780 + a * 42,
              y = 425 + (v[2] * Math.cos(tr) - b * Math.sin(tr)) * 42;
            return (
              <g key={label}>
                <line x1="780" y1="425" x2={x} y2={y} stroke="#b2d4d8" />
                <text x={x + 4} y={y + 4} fill="#b2d4d8" fontSize="10">
                  {label}
                </text>
              </g>
            );
          })}
          <text x="20" y="25" fill="#9cc3c9" fontSize="12">
            {t("SUPERFICIE = 0 km · PROFUNDIDAD ↓", "SURFACE = 0 km · DEPTH ↓")}
          </text>
          <text x="20" y="480" fill="#8ba8b5" fontSize="11">
            {t("Este / Norte (km)", "East / North (km)")} ·{" "}
            {t("Escala vertical", "Vertical scale")} ×{exaggeration}
          </text>
          {surfaceMap && volume && (
            <SurfaceGeography
              origin={volume.origin}
              project={project}
              frame={[]}
              events={visible.map((p) => records.get(p.id)!)}
              english={english}
              locatorOnly
              locatorOffset={highlighted ? 228 : 0}
              cameraCenter={[
                bounds.center[0] + pan[0],
                bounds.center[1] + pan[1],
              ]}
              cameraSpan={span / zoom}
              onPan={(east, north) =>
                setPan((previous) => [previous[0] + east, previous[1] + north])
              }
            />
          )}
          {!points.length && (
            <text x="440" y="250" textAnchor="middle" fill="#9cb4bf">
              {t(
                "Sin eventos para estos filtros",
                "No events for these filters",
              )}
            </text>
          )}
        </svg>
        {highlighted && <aside className="subsurface-event-card" aria-label={t("Sismo seleccionado", "Selected earthquake")}>
          <button onClick={onClearSelection} aria-label={t("Cerrar ficha del sismo", "Close earthquake details")}>×</button>
          <strong style={{color:magnitudeColor(highlighted.magnitude)}}>M {highlighted.magnitude}</strong>
          <p>{highlighted.place}</p>
          <span>{highlighted.latitude.toFixed(5)}°, {highlighted.longitude.toFixed(5)}°</span>
          <span>{t("Profundidad", "Depth")}: {highlighted.depth} km</span>
          <span>{new Date(highlighted.timestamp).toLocaleString(english?"en-US":"es-PA",{timeZone:"America/Panama"})} · Panamá</span>
          <span>{t("Error horizontal publicado", "Published horizontal error")}: {highlighted.horizontal_error_km == null ? t("no disponible", "unavailable") : `${highlighted.horizontal_error_km} km`}</span>
          <span>{t("Error de profundidad publicado", "Published depth error")}: {highlighted.depth_error_km == null ? t("no disponible", "unavailable") : `${highlighted.depth_error_km} km`}</span>
          <small>{highlighted.source_id.toUpperCase()} · {highlighted.status === "reviewed" ? t("Revisado", "Reviewed") : t("Preliminar / automático", "Preliminary / automatic")}</small>
        </aside>}
        <div className="camera-controls">
          <label>
            {t("Arrastre", "Drag mode")}
            <select
              value={interaction}
              onChange={(e) => setInteraction(e.target.value)}
            >
              <option value="pan">{t("Desplazar", "Pan")}</option>
              <option value="rotate">{t("Rotar", "Rotate")}</option>
            </select>
          </label>
          <label>
            {t("Rotación", "Rotation")}
            <input
              type="range"
              min="-180"
              max="180"
              value={yaw}
              onChange={(e) => setYaw(Number(e.target.value))}
            />
          </label>
          <label>
            {t("Inclinación", "Tilt")}
            <input
              type="range"
              min="-80"
              max="80"
              value={tilt}
              onChange={(e) => setTilt(Number(e.target.value))}
            />
          </label>
          <label>
            Zoom
            <input
              type="range"
              min="1"
              max="8"
              step=".1"
              value={zoom}
              onChange={(e) => setZoom(Number(e.target.value))}
            />
          </label>
          <output aria-label={t("Nivel de zoom", "Zoom level")}>
            ×{zoom.toFixed(1)}
          </output>
        </div>
      </div>
      {surfaceMap && showTerrain && <p className="terrain-attribution">DEM: Mapzen / SRTM & GMTED2010 (USGS). <a href="https://github.com/tilezen/joerd/blob/master/docs/attribution.md" target="_blank" rel="noopener noreferrer">{t("Fuentes y resolución", "Sources and resolution")}</a></p>}
      {volume?.moment_coverage && (
        <p>
          {t("Momento Mw disponible", "Mw moment coverage")}:{" "}
          {volume.moment_coverage.eligible_events}/
          {volume.moment_coverage.total_events} ·{" "}
          {volume.voxel_weight === "seismic_moment_nm"
            ? t(
                "Opacidad por momento N·m (escala logarítmica); sin Mw, solo contorno.",
                "Opacity by moment N·m (log scale); without Mw, outline only.",
              )
            : t(
                "Vista ponderada por conteo; las magnitudes sin tipo Mw no se convierten.",
                "Count-weighted view; magnitudes without Mw type are not converted.",
              )}
        </p>
      )}
      <div className="volume-summary">
        <span>
          {voxels.length}{" "}
          {t(
            "vóxeles ocupados · conteo de observaciones",
            "occupied voxels · observation counts",
          )}
        </span>
        <span>
          {t("Origen", "Origin")}: {volume?.origin.latitude.toFixed(3)}°,{" "}
          {volume?.origin.longitude.toFixed(3)}°
        </span>
        <span>
          {t("Extensión E / N / profundidad", "Extent E / N / depth")}:{" "}
          {[0, 1, 2]
            .map((i) =>
              (i === 2 && points.length
                ? Math.max(...points.map((p) => p.position[2])) -
                  Math.min(...points.map((p) => p.position[2]))
                : points.length
                  ? Math.max(...points.map((p) => p.position[i])) -
                    Math.min(...points.map((p) => p.position[i]))
                  : 0
              ).toFixed(1),
            )
            .join(" / ")}{" "}
          km
        </span>
      </div>
      {modeled && (
        <div className="layer-model-results" role="status">
          <b>
            {meshTriangles.length}{" "}
            {t(
              "triángulos visibles de capas observadas",
              "visible observed-layer triangles",
            )}
          </b>
          <p>
            {t(
              "Interpolación entre eventos cercanos en posición y profundidad. Los huecos quedan abiertos; no se extrapolan capas fuera de los datos.",
              "Interpolation between events close in position and depth. Gaps remain open; layers are not extrapolated beyond observations.",
            )}
          </p>
          {meshes.map((m) => (
            <p key={m.group_id}>
              {t("Grupo", "Group")} {m.number}:{" "}
              {m.status === "modeled"
                ? `${m.triangles.length} ${t("triángulos", "triangles")}`
                : statuses[m.status] || m.status}
              {` · ${m.supported_event_count ?? "—"} ${t("observaciones conectadas", "supported observations")} · ${m.unsupported_event_count ?? "—"} ${t("sin soporte", "unsupported")}`}
              {` · ${t("límites", "limits")} ${m.horizontal_limit_km ?? "—"} km / ${m.vertical_limit_km ?? "—"} km`}
              {m.ambiguous_observations > 0
                ? ` · ${m.ambiguous_observations} ${t("observaciones de profundidad ambigua excluidas", "ambiguous-depth observations excluded")}`
                : ""}
            </p>
          ))}
          {meshes.flatMap((m) =>
            (m.sheets || []).map((sheet, i) => (
              <p key={`${m.group_id}:${i}`}>
                {t("Grupo", "Group")} {m.number} · {sheet.min_depth}–
                {sheet.max_depth} km: {sheet.observations}{" "}
                {t("eventos", "events")} · {sheet.triangles}{" "}
                {t("triángulos", "triangles")} ·{" "}
                {statuses[sheet.status] || t("Con soporte", "Supported")}
              </p>
            )),
          )}
          <small>
            {t(
              "Superficies exploratorias, no capas tectónicas confirmadas. El corte de vista oculta triángulos que crucen su límite.",
              "Exploratory surfaces, not confirmed tectonic layers. The view slice hides triangles crossing its limit.",
            )}
          </small>
        </div>
      )}
      <div className="plane-results">
        {planes.map((p) => (
          <article key={p.group_id}>
            <b style={{ color: p.color }}>
              {t("Grupo", "Group")} {p.number}
            </b>
            <p>
              {p.status === "candidate"
                ? `${t("Plano geométrico candidato", "Geometric candidate plane")} · ${t("rumbo axial", "axial strike")} ${p.strike_deg === null ? "—" : p.strike_deg?.toFixed(1) + "°"} · ${t("buzamiento", "dip")} ${p.dip_deg?.toFixed(1)}°`
                : statuses[p.status] || p.status}
            </p>
            {p.constant_depth && (
              <p>
                {t(
                  "Profundidades iguales: el plano horizontal refleja esta selección o los valores del catálogo; no identifica una capa tectónica por sí solo.",
                  "Equal depths: the horizontal plane reflects this selection or catalog values; it does not independently identify a tectonic layer.",
                )}
              </p>
            )}
            {p.status === "candidate" && (
              <small>
                {p.inlier_count}/{p.sample_count}{" "}
                {t("puntos ajustados", "fitted points")} · RMS{" "}
                {p.rms_km?.toFixed(2)} km ·{" "}
                {p.extent_km?.map((v) => v.toFixed(1)).join(" × ")} km
              </small>
            )}
          </article>
        ))}
      </div>
      <p className="cluster-help">
        {t(
          "Los planos representan ajustes a los puntos, no fallas confirmadas. El residual configurado es un criterio geométrico, no incertidumbre de localización. Los vóxeles cuentan eventos; no estiman energía. Una grilla de 1 km no implica precisión de 1 km. El corte filtra puntos y vóxeles; los planos conservan el ajuste del grupo completo.",
          "Planes fit the points and are not confirmed faults. The configured residual threshold is geometric, not location uncertainty. Voxels count events, not energy. A 1 km grid does not imply 1 km accuracy. The depth slice filters points and voxels; planes retain the full-group fit.",
        )}
      </p>
    </section>
  );
}
