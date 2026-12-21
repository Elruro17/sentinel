"use client";
import { useEffect, useRef, useState } from "react";
import * as maplibregl from "maplibre-gl";
import type { ClusterGroup } from "./ClusteringPanel";
import type {ExposureLayers} from "./ResearchPanel";
import type { Volume } from "./SubsurfaceView";
import { subsurfaceLayer } from "../lib/subsurfaceLayer";
maplibregl.setWorkerUrl(
  new URL(
    "maplibre-gl/dist/maplibre-gl-worker.mjs",
    import.meta.url,
  ).toString(),
);
export type Event = {
  id: string;
  timestamp: string;
  latitude: number;
  longitude: number;
  depth: number;
  magnitude: number;
  horizontal_error_km?:number|null;
  depth_error_km?:number|null;
  magnitude_error?:number|null;
  source_id: string;
  status: string;
  place: string;
  url: string;
  layer: string;
  h3_cell: string;
  cluster_id: string | null;
  cluster_color: string;
};
export default function SeismicMap({
  events,
  selected,
  onSelect,
  english,
  showClusters,
  selectedGroup,
  volume,
  exposure,
}: {
  events: Event[];
  showClusters: boolean;
  selectedGroup: ClusterGroup | null;
  volume: Volume | null;
  exposure: ExposureLayers | null;
  selected: Event | null;
  onSelect: (event: Event) => void;
  english: boolean;
}) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const records = useRef(events);
  const select = useRef(onSelect);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [terrain, setTerrain] = useState(true);
  const [pitch, setPitch] = useState(0);
  const [subsurface, setSubsurface] = useState(false);
  const [terrainFailed, setTerrainFailed] = useState(false);
  const [showPopulation,setShowPopulation]=useState(true),[showFacilities,setShowFacilities]=useState(true);
  records.current = events;
  select.current = onSelect;
  useEffect(()=>{
    const instance=map.current;if(!instance||!ready||!exposure)return;
    if(!instance.getSource("civil-population")){
      instance.addSource("civil-population",{type:"geojson",data:exposure.population});
      instance.addLayer({id:"civil-population",type:"fill",source:"civil-population",paint:{"fill-color":["case",["==",["get","density"],null],"#72818b",["interpolate",["linear"],["get","density"],0,"#34567f",25,"#5674b0",250,"#bd77cf",1000,"#ee8a9c",5000,"#ffdc8a"]],"fill-opacity":.4}},"events");
    }else (instance.getSource("civil-population") as maplibregl.GeoJSONSource).setData(exposure.population);
    if(!instance.getSource("civil-facilities")){
      instance.addSource("civil-facilities",{type:"geojson",data:exposure.infrastructure});
      instance.addLayer({id:"civil-facilities",type:"circle",source:"civil-facilities",paint:{"circle-radius":5,"circle-color":["match",["get","kind"],"hospital","#ff8b8b","clinic","#ffbb83","fire_station","#8dccff","#be9bff"],"circle-stroke-color":"white","circle-stroke-width":1}},"events");
    }else (instance.getSource("civil-facilities") as maplibregl.GeoJSONSource).setData(exposure.infrastructure);
    instance.setLayoutProperty("civil-population","visibility",showPopulation?"visible":"none");
    instance.setLayoutProperty("civil-facilities","visibility",showFacilities?"visible":"none");
  },[ready,exposure,showPopulation,showFacilities]);
  useEffect(()=>{
    const instance=map.current;if(!instance||!ready||!instance.getLayer("civil-facilities"))return;
    const handler=(event:maplibregl.MapLayerMouseEvent)=>{
      const f=event.features?.[0];if(!f)return;
      const text=document.createElement("div");text.textContent=`${f.properties.name} · ${f.properties.kind} · ${f.properties.source || "Inventory"} (${english?"not officially verified":"sin verificación oficial"})`;
      new maplibregl.Popup().setLngLat(event.lngLat).setDOMContent(text).addTo(instance);
    };
    instance.on("click","civil-facilities",handler);return()=>{instance.off("click","civil-facilities",handler);};
  },[ready,exposure,english]);
  useEffect(() => {
    const instance = map.current;
    if (!instance || !ready) return;
    if (instance.getLayer("sentinel-subsurface"))
      instance.removeLayer("sentinel-subsurface");
    if (subsurface && volume)
      instance.addLayer(
        subsurfaceLayer(events, volume, selectedGroup?.id || null),
      );
    return () => {
      if (instance.getLayer("sentinel-subsurface"))
        instance.removeLayer("sentinel-subsurface");
    };
  }, [events, volume, subsurface, ready, selectedGroup]);
  useEffect(() => {
    if (!container.current) return;
    let instance: maplibregl.Map;
    try {
      instance = new maplibregl.Map({
        container: container.current,
        style: "https://demotiles.maplibre.org/style.json",
        center: [-80.4, 8.3],
        zoom: 6,
        pitch: 0,
        maxPitch: 70,
        dragPan: true,
        dragRotate: false,
        maxZoom: 20,
        attributionControl: { compact: true },
      });
    } catch {
      setFailed(true);
      return;
    }
    map.current = instance;
    instance.addControl(new maplibregl.NavigationControl(), "top-right");
    instance.on("error", (error) => {
      if (
        ("sourceId" in error && error.sourceId === "terrain-dem") ||
        error.error.message.includes("elevation-tiles-prod")
      )
        setTerrainFailed(true);
      else setFailed(true);
    });
    instance.on("pitchend", () => setPitch(Math.round(instance.getPitch())));
    instance.on("load", () => {
      instance.addSource("terrain-dem", {
        type: "raster-dem",
        tiles: [
          "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png",
        ],
        encoding: "terrarium",
        tileSize: 256,
        maxzoom: 15,
        attribution:
          'Terrain: Mapzen / SRTM & GMTED2010 courtesy of USGS / ETOPO1 NOAA · <a href="https://github.com/tilezen/joerd/blob/master/docs/attribution.md" target="_blank">Data sources</a>',
      });
      instance.addLayer({
        id: "terrain-shade",
        type: "hillshade",
        source: "terrain-dem",
        paint: { "hillshade-exaggeration": 0.45 },
      });
      instance.addSource("events", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      instance.addLayer({
        id: "events",
        type: "circle",
        source: "events",
        paint: {
          "circle-radius": [
            "interpolate",
            ["linear"],
            ["get", "magnitude"],
            1,
            4,
            6,
            18,
          ],
          "circle-color": [
            "match",
            ["get", "layer"],
            "shallow",
            "#f5b965",
            "intermediate",
            "#65d8d0",
            "#ab9cf4",
          ],
          "circle-opacity": 0.8,
          "circle-stroke-width": 1.5,
          "circle-stroke-color": "#fff",
        },
      });
      setReady(true);
    });
    instance.on("click", "events", (e) => {
      const id = e.features?.[0]?.properties?.id;
      const event = records.current.find((x) => x.id === id);
      if (event) select.current(event);
    });
    instance.on("mouseenter", "events", () => {
      instance.getCanvas().style.cursor = "pointer";
    });
    instance.on("mouseleave", "events", () => {
      instance.getCanvas().style.cursor = "";
    });
    return () => {
      instance.remove();
      map.current = null;
    };
  }, []);
  useEffect(() => {
    if (!ready) return;
    const source = map.current?.getSource("events") as maplibregl.GeoJSONSource;
    source?.setData({
      type: "FeatureCollection",
      features: events.map((e) => ({
        type: "Feature",
        geometry: { type: "Point", coordinates: [e.longitude, e.latitude] },
        properties: {
          id: e.id,
          magnitude: e.magnitude,
          layer: e.layer,
          cluster_id: e.cluster_id,
          cluster_color: e.cluster_color,
        },
      })),
    });
  }, [events, ready]);
  useEffect(() => {
    if (!ready || !map.current) return;
    map.current.setPaintProperty(
      "events",
      "circle-color",
      showClusters
        ? ["get", "cluster_color"]
        : [
            "match",
            ["get", "layer"],
            "shallow",
            "#f5b965",
            "intermediate",
            "#65d8d0",
            "#ab9cf4",
          ],
    );
    map.current.setPaintProperty(
      "events",
      "circle-opacity",
      selectedGroup
        ? ["case", ["==", ["get", "cluster_id"], selectedGroup.id], 0.9, 0.15]
        : 0.8,
    );
    map.current.setPaintProperty(
      "events",
      "circle-stroke-width",
      selectedGroup
        ? ["case", ["==", ["get", "cluster_id"], selectedGroup.id], 2.5, 0.5]
        : 1.5,
    );
  }, [ready, showClusters, selectedGroup]);
  useEffect(() => {
    if (!ready || !map.current) return;
    map.current.setTerrain(
      terrain ? { source: "terrain-dem", exaggeration: 1 } : null,
    );
    map.current.setLayoutProperty(
      "terrain-shade",
      "visibility",
      terrain ? "visible" : "none",
    );
  }, [ready, terrain]);
  useEffect(() => {
    if (ready) map.current?.jumpTo({ pitch });
  }, [pitch, ready]);
  useEffect(() => {
    if (!ready || !map.current) return;
    if (!selected) {
      if (selectedGroup)
        map.current.flyTo({
          center: [selectedGroup.longitude, selectedGroup.latitude],
          zoom: 7,
        });
      return;
    }
    const markerElement = document.createElement("div");
    markerElement.className = "selected-epicenter";
    markerElement.setAttribute("role", "img");
    markerElement.setAttribute(
      "aria-label",
      `${english ? "Selected epicenter" : "Epicentro seleccionado"}: ${selected.place}`,
    );
    const marker = new maplibregl.Marker({ element: markerElement })
      .setLngLat([selected.longitude, selected.latitude])
      .addTo(map.current);
    const content = document.createElement("div");
    const heading = document.createElement("strong");
    heading.textContent = selected.place;
    const description = document.createElement("p");
    description.textContent = `M ${selected.magnitude.toFixed(1)} · ${selected.depth} km · ${selected.latitude.toFixed(4)}°, ${selected.longitude.toFixed(4)}°`;
    content.append(heading, description);
    const popup = new maplibregl.Popup({
      closeButton: false,
      closeOnClick: false,
      offset: 22,
      maxWidth: "260px",
    })
      .setLngLat([selected.longitude, selected.latitude])
      .setDOMContent(content)
      .addTo(map.current);
    map.current.flyTo({
      center: [selected.longitude, selected.latitude],
      zoom: 10,
      essential: true,
    });
    return () => {
      marker.remove();
      popup.remove();
    };
  }, [selected?.id, selectedGroup?.id, ready, english]);

  return (
    <div className="map-wrap">
      <div ref={container} className="map" />
      <details className="terrain-control"><summary>{english?"Layers and view · population / DEM":"Capas y vista · población / DEM"}</summary>
        <label>
          <input
            type="checkbox"
            checked={terrain}
            onChange={(e) => setTerrain(e.target.checked)}
          />{" "}
          {english ? "Elevation / DEM" : "Elevación / DEM"}
        </label>
        <label><input type="checkbox" checked={showPopulation} onChange={e=>setShowPopulation(e.target.checked)} />{english?"Population / H3":"Población / H3"}</label>
        <label><input type="checkbox" checked={showFacilities} onChange={e=>setShowFacilities(e.target.checked)} />{english?"Hospitals / emergency facilities":"Hospitales / emergencias"}</label>
        {showPopulation && <small>{english?"Known people/km²: blue 0 → purple 250 → pink 1,000 → yellow 5,000 · gray = NoData":"Personas conocidas/km²: azul 0 → violeta 250 → rosado 1.000 → amarillo 5.000 · gris = sin datos"}</small>}
        <small>
          {english
            ? "Mapzen terrain · vertical scale ×1"
            : "Relieve Mapzen · escala vertical ×1"}
        </small>
        <label>
          {english ? "Map tilt" : "Inclinación del mapa"} {pitch}°
          <input
            type="range"
            min="0"
            max="70"
            value={pitch}
            onChange={(e) => setPitch(Number(e.target.value))}
          />
        </label>
        <button onClick={() => setPitch(0)}>
          {english ? "Top view" : "Vista desde arriba"}
        </button>
        <label>
          <input
            type="checkbox"
            checked={subsurface}
            onChange={(e) => setSubsurface(e.target.checked)}
          />
          {english ? "Subsurface · X-ray" : "Subsuelo · rayos X"}
        </label>
        {subsurface && (
          <small>
            {english
              ? "Depth ×1 below sea level · tilt to see stems and candidate meshes"
              : "Profundidad ×1 bajo nivel del mar · inclina para ver estacas y mallas candidatas"}
          </small>
        )}
      </details>
      {terrainFailed && terrain && (
        <div className="terrain-warning">
          {english
            ? "Elevation unavailable from provider."
            : "Elevación no disponible desde el proveedor."}
        </div>
      )}
      {failed && (
        <div className="map-warning">
          {english
            ? "Basemap unavailable. Observations remain in the list."
            : "Mapa base no disponible. Consulta las observaciones en la lista."}
        </div>
      )}
      <div className="map-label">
        {selected
          ? english
            ? "SELECTED EPICENTER"
            : "EPICENTRO SELECCIONADO"
          : "PANAMÁ"}
        <span>
          {selected
            ? `${selected.latitude.toFixed(4)}°, ${selected.longitude.toFixed(4)}° · ${selected.depth} km`
            : "07°–10° N / 77°–83° W"}
        </span>
      </div>
    </div>
  );
}
