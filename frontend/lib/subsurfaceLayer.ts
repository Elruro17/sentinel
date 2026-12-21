import { MercatorCoordinate, type CustomLayerInterface } from "maplibre-gl";
import type { Volume } from "../components/SubsurfaceView";
import type { Event } from "../components/SeismicMap";

// Inverse of the backend local azimuthal-equidistant east/north projection.
function geographic(
  point: number[],
  origin: Volume["origin"],
): [number, number] {
  const [east, north] = point;
  const rho = Math.hypot(east, north);
  if (rho < 1e-10) return [origin.longitude, origin.latitude];
  const lat = (origin.latitude * Math.PI) / 180;
  const lon = (origin.longitude * Math.PI) / 180;
  const c = rho / 6371.0088;
  const phi = Math.asin(
    Math.cos(c) * Math.sin(lat) + (north * Math.sin(c) * Math.cos(lat)) / rho,
  );
  const lambda =
    lon +
    Math.atan2(
      east * Math.sin(c),
      rho * Math.cos(lat) * Math.cos(c) - north * Math.sin(lat) * Math.sin(c),
    );
  return [(lambda * 180) / Math.PI, (phi * 180) / Math.PI];
}

export function subsurfaceLayer(
  events: Event[],
  volume: Volume,
  groupId: string | null,
): CustomLayerInterface {
  const lines: number[] = [],
    triangles: number[] = [],
    points: number[] = [];
  function vertex(
    target: number[],
    lnglat: [number, number],
    depth: number,
    color: string,
    alpha: number,
  ) {
    const p = MercatorCoordinate.fromLngLat(lnglat, -depth * 1000);
    const rgb = [1, 3, 5].map((i) => parseInt(color.slice(i, i + 2), 16) / 255);
    target.push(p.x, p.y, p.z, ...rgb.map((c) => c * alpha), alpha);
  }
  for (const event of events.filter(
    (e) => !groupId || e.cluster_id === groupId,
  )) {
    const ll: [number, number] = [event.longitude, event.latitude];
    vertex(lines, ll, 0, event.cluster_color, 0.6);
    vertex(lines, ll, event.depth, event.cluster_color, 0.6);
    vertex(points, ll, event.depth, event.cluster_color, 1);
  }
  for (const mesh of volume.layer_meshes.filter(
    (m) => !groupId || m.group_id === groupId,
  )) {
    for (const face of mesh.triangles)
      for (const index of face) {
        const p = mesh.vertices[index];
        vertex(triangles, geographic(p, volume.origin), p[2], mesh.color, 0.3);
      }
  }
  for (const plane of volume.planes.filter(
    (p) => p.status === "candidate" && (!groupId || p.group_id === groupId),
  )) {
    if (!plane.corners) continue;
    for (const i of [0, 1, 2, 0, 2, 3]) {
      const p = plane.corners[i];
      vertex(triangles, geographic(p, volume.origin), p[2], plane.color, 0.2);
    }
  }
  let program: WebGLProgram | null = null;
  let buffers: WebGLBuffer[] = [];
  let vao: WebGLVertexArrayObject | null = null;
  return {
    id: "sentinel-subsurface",
    type: "custom",
    renderingMode: "3d",
    onAdd(_map, gl) {
      const shader = (type: number, source: string) => {
        const result = gl.createShader(type)!;
        gl.shaderSource(result, source);
        gl.compileShader(result);
        if (!gl.getShaderParameter(result, gl.COMPILE_STATUS))
          throw new Error(
            gl.getShaderInfoLog(result) || "Shader compilation failed",
          );
        return result;
      };
      const vs = shader(
        gl.VERTEX_SHADER,
        `#version 300 es
        in vec3 position; in vec4 color; uniform mat4 matrix; out vec4 tint;
        void main(){ gl_Position=matrix*vec4(position,1.0); gl_Position.z=0.0; gl_PointSize=7.0; tint=color; }`,
      );
      const fs = shader(
        gl.FRAGMENT_SHADER,
        `#version 300 es
        precision highp float; in vec4 tint; out vec4 outputColor;
        void main(){ outputColor=tint; }`,
      );
      program = gl.createProgram()!;
      gl.attachShader(program, vs);
      gl.attachShader(program, fs);
      gl.linkProgram(program);
      gl.deleteShader(vs);
      gl.deleteShader(fs);
      if (!gl.getProgramParameter(program, gl.LINK_STATUS))
        throw new Error("Subsurface program link failed");
      vao = gl.createVertexArray();
      buffers = [triangles, lines, points].map((data) => {
        const buffer = gl.createBuffer()!;
        gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(data), gl.STATIC_DRAW);
        return buffer;
      });
    },
    render(gl, options) {
      if (!program) return;
      gl.useProgram(program);
      gl.bindVertexArray(vao);
      // X-ray overlay shares DEM camera but deliberately reveals below-ground geometry.
      gl.disable(gl.DEPTH_TEST);
      gl.disable(gl.STENCIL_TEST);
      gl.disable(gl.CULL_FACE);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.depthMask(false);
      gl.uniformMatrix4fv(
        gl.getUniformLocation(program, "matrix"),
        false,
        new Float32Array(options.defaultProjectionData.mainMatrix),
      );
      const pos = gl.getAttribLocation(program, "position"),
        color = gl.getAttribLocation(program, "color");
      [triangles, lines, points].forEach((data, i) => {
        gl.bindBuffer(gl.ARRAY_BUFFER, buffers[i]);
        gl.enableVertexAttribArray(pos);
        gl.vertexAttribPointer(pos, 3, gl.FLOAT, false, 28, 0);
        gl.enableVertexAttribArray(color);
        gl.vertexAttribPointer(color, 4, gl.FLOAT, false, 28, 12);
        gl.drawArrays(
          [gl.TRIANGLES, gl.LINES, gl.POINTS][i],
          0,
          data.length / 7,
        );
      });
      gl.bindVertexArray(null);
      gl.depthMask(true);
    },
    onRemove(_map, gl) {
      buffers.forEach((b) => gl.deleteBuffer(b));
      if (program) gl.deleteProgram(program);
      if (vao) gl.deleteVertexArray(vao);
    },
  };
}
