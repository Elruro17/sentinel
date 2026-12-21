"use client";
import { useMemo, useRef } from "react";
import geography from "../data/surface_countries.json";
import type { Event } from "./SeismicMap";
type Vec = [number, number, number];
type Geometry = { type: string; coordinates: number[][][] | number[][][][] };
function rings(geometry: Geometry): number[][][] {
  return geometry.type === "Polygon"
    ? (geometry.coordinates as number[][][])
    : (geometry.coordinates as number[][][][]).flat();
}
function local(
  lon: number,
  lat: number,
  origin: { latitude: number; longitude: number },
): Vec {
  const rad = Math.PI / 180,
    phi = lat * rad,
    center = origin.latitude * rad,
    delta = (lon - origin.longitude) * rad;
  const angle = Math.acos(
    Math.max(
      -1,
      Math.min(
        1,
        Math.sin(center) * Math.sin(phi) +
          Math.cos(center) * Math.cos(phi) * Math.cos(delta),
      ),
    ),
  );
  const factor = Math.abs(angle) < 1e-10 ? 1 : angle / Math.sin(angle);
  return [
    6371.0088 * factor * Math.cos(phi) * Math.sin(delta),
    6371.0088 *
      factor *
      (Math.cos(center) * Math.sin(phi) -
        Math.sin(center) * Math.cos(phi) * Math.cos(delta)),
    0,
  ];
}
export default function SurfaceGeography({
  origin,
  project,
  frame,
  events,
  english,
  surfaceOnly = false,
  outlineOnly = false,
  locatorOnly = false,
  cameraCenter,
  cameraSpan = 100,
  onPan,
  locatorOffset = 0,
}: {
  origin: { latitude: number; longitude: number };
  project: (p: Vec) => number[];
  frame: Vec[];
  events: Event[];
  english: boolean;
  surfaceOnly?: boolean;
  outlineOnly?: boolean;
  locatorOnly?: boolean;
  cameraCenter?: [number, number];
  cameraSpan?: number;
  onPan?: (east: number, north: number) => void;
  locatorOffset?: number;
}) {
  const drag = useRef<{ x: number; y: number } | null>(null);
  const shapes = useMemo(
    () =>
      geography.features.map((f) => ({
        name: f.properties.name,
        rings: rings(f.geometry as Geometry),
        local: rings(f.geometry as Geometry).map((r) =>
          r.map(([lon, lat]) => local(lon, lat, origin)),
        ),
      })),
    [origin.latitude, origin.longitude],
  );
  const path = (rs: number[][][], projection: (p: number[]) => number[]) =>
    rs
      .map(
        (r) =>
          r
            .map(
              (p, i) =>
                `${i ? "L" : "M"}${projection(p).slice(0, 2).join(",")}`,
            )
            .join(" ") + " Z",
      )
      .join(" ");
  const kmLon = 111.195 * Math.cos((origin.latitude * Math.PI) / 180);
  const center = cameraCenter || [0, 0];
  const ll = [origin.longitude + center[0] / kmLon, origin.latitude + center[1] / 111.195];
  // Keep Panama and the camera footprint inside the locator even after horizontal navigation.
  const west=Math.min(-90,ll[0]-cameraSpan/2/kmLon-.2);
  const east=Math.max(-74,ll[0]+cameraSpan/2/kmLon+.2);
  const south=Math.min(2,ll[1]-cameraSpan/2/111.195-.2);
  const north=Math.max(12,ll[1]+cameraSpan/2/111.195+.2);
  const miniScaleX=192/(east-west),miniScaleY=103/(north-south);
  const mini = ([lon,lat]:number[]) => [668+(lon-west)*miniScaleX,42+(north-lat)*miniScaleY];
  const lo = mini([
    ll[0] - cameraSpan / 2 / kmLon,
    ll[1] + cameraSpan / 2 / 111.195,
  ]);
  const hi = mini([
    ll[0] + cameraSpan / 2 / kmLon,
    ll[1] - cameraSpan / 2 / 111.195,
  ]);
  return (
    <g pointerEvents="none">
      <defs>
        <clipPath id="geographic-surface">
          <polygon
            points={frame
              .map((p) => project(p).slice(0, 2).join(","))
              .join(" ")}
          />
        </clipPath>
        <clipPath id="locator-clip">
          <rect x="668" y="42" width="192" height="103" />
        </clipPath>
      </defs>
      {!locatorOnly && (
        <g clipPath="url(#geographic-surface)">
          {shapes.map((s) => (
            <path
              key={s.name}
              d={path(s.local, (p) => project(p as Vec))}
              fill={outlineOnly ? "none" : s.name === "Panama" ? "#477f68" : "#324c47"}
              fillOpacity=".8"
              stroke="#9dbfaf"
              strokeWidth="1.2"
              fillRule="evenodd"
            >
              <title>{s.name}</title>
            </path>
          ))}
        </g>
      )}
      {!surfaceOnly && (
        <g
          data-locator="true"
          transform={`translate(0 ${locatorOffset})`}
          pointerEvents="all"
          onPointerDown={(e) => {
            if (e.button !== 0) return;
            e.stopPropagation();
            e.preventDefault();
            const q = new DOMPoint(e.clientX, e.clientY).matrixTransform(
              e.currentTarget.ownerSVGElement!.getScreenCTM()!.inverse(),
            );
            drag.current = { x: q.x, y: q.y };
            e.currentTarget.setPointerCapture(e.pointerId);
          }}
          onPointerMove={(e) => {
            if (!drag.current || !onPan) return;
            e.stopPropagation();
            const q = new DOMPoint(e.clientX, e.clientY).matrixTransform(
              e.currentTarget.ownerSVGElement!.getScreenCTM()!.inverse(),
            );
            onPan(
              ((q.x - drag.current.x) / miniScaleX) * kmLon,
              (-(q.y - drag.current.y) / miniScaleY) * 111.195,
            );
            drag.current = { x: q.x, y: q.y };
          }}
          onPointerUp={(e) => {
            e.stopPropagation();
            drag.current = null;
            if (e.currentTarget.hasPointerCapture(e.pointerId))
              e.currentTarget.releasePointerCapture(e.pointerId);
          }}
          onPointerCancel={() => {
            drag.current = null;
          }}
          style={{ cursor: "grab" }}
        >
          <rect
            x="660"
            y="18"
            width="210"
            height="140"
            rx="5"
            fill="#0c202c"
            fillOpacity=".95"
            stroke="#416571"
          />
          <text x="671" y="34" fill="#c4e2df" fontSize="11">
            PANAMÁ · {english ? "LOCATION" : "UBICACIÓN"}
          </text>
          <g clipPath="url(#locator-clip)">
            {shapes.map((s) => (
              <path
                key={s.name}
                d={path(s.rings, mini)}
                fill={s.name === "Panama" ? "#529b7f" : "#304f51"}
                stroke="#8dbaa8"
                strokeWidth=".6"
                fillRule="evenodd"
              />
            ))}
            {
              <rect
                x={lo[0] - 2}
                y={lo[1] - 2}
                width={Math.max(4, hi[0] - lo[0] + 4)}
                height={Math.max(4, hi[1] - lo[1] + 4)}
                fill="#f5b965"
                fillOpacity=".2"
                stroke="#f5b965"
                strokeWidth="1.5"
              />
            }
          </g>
          <text x="671" y="150" fill="#a7bfc8" fontSize="9">
            {english
              ? "Drag amber area · approximate view"
              : "Arrastra ámbar · vista aproximada"}{" "}
            · Natural Earth
          </text>
        </g>
      )}
    </g>
  );
}
