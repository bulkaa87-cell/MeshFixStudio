// MeshFix Web: the 3D view (WebGL2).
//
// The surfaces are indexed triangles; the flat shade comes from the screen
// derivatives of the position (no normal per vertex: less memory on a
// phone). The problem edges are lines on top.
// One finger (or the left mouse button): turn. Two fingers: zoom and move.
// The wheel: zoom. The right mouse button: move. A double tap: fit.

const VS = `#version 300 es
in vec3 pos;
uniform mat4 mvp;
uniform mat4 mv;
out vec3 vpos;
void main() {
  vpos = (mv * vec4(pos, 1.0)).xyz;
  gl_Position = mvp * vec4(pos, 1.0);
}`;

const FS = `#version 300 es
precision highp float;
in vec3 vpos;
uniform vec3 color;
uniform float lit;
out vec4 frag;
void main() {
  if (lit < 0.5) { frag = vec4(color, 1.0); return; }
  vec3 n = normalize(cross(dFdx(vpos), dFdy(vpos)));
  vec3 v = normalize(-vpos);
  float d = abs(dot(n, v));
  vec3 c = color * (0.32 + 0.68 * d) + vec3(0.08) * pow(d, 24.0);
  // The back of a face (inside of the mesh): darker.
  if (dot(n, v) < 0.0) c *= 0.55;
  frag = vec4(c, 1.0);
}`;

function hex(c) {
  const v = parseInt(c.slice(1), 16);
  return [((v >> 16) & 255) / 255, ((v >> 8) & 255) / 255, (v & 255) / 255];
}

export const COLORS = {
  body: "#b9c4cf",
  bodies: ["#9fb7d4", "#e0b07a", "#9fd0a4", "#d49fc4", "#d4cf8f", "#8fcfd0", "#c4a88f", "#b0a4e0"],
  open: "#ff2d2d",
  nm: "#ffd23f",
  flip: "#e252d8",
};

export class View {
  constructor(canvas) {
    this.canvas = canvas;
    const gl = canvas.getContext("webgl2", { antialias: true, preserveDrawingBuffer: true });
    if (!gl) throw new Error("WebGL2 is not available");
    this.gl = gl;
    this.prog = this._program(VS, FS);
    this.loc = {
      pos: gl.getAttribLocation(this.prog, "pos"),
      mvp: gl.getUniformLocation(this.prog, "mvp"),
      mv: gl.getUniformLocation(this.prog, "mv"),
      color: gl.getUniformLocation(this.prog, "color"),
      lit: gl.getUniformLocation(this.prog, "lit"),
    };
    this.meshes = [];
    this.lines = [];
    this.show = { open: true, nm: true, flip: true };
    this.center = [0, 0, 0];
    this.radius = 1;
    this.yaw = -0.7;
    this.pitch = 0.5;
    this.dist = 3;
    this.pan = [0, 0];
    this._dirty = true;
    this._input();
    new ResizeObserver(() => this.redraw()).observe(canvas);
    const loop = () => {
      if (this._dirty) this._draw();
      requestAnimationFrame(loop);
    };
    requestAnimationFrame(loop);
  }

  _program(vs, fs) {
    const gl = this.gl;
    const sh = (type, src) => {
      const s = gl.createShader(type);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      return s;
    };
    const p = gl.createProgram();
    gl.attachShader(p, sh(gl.VERTEX_SHADER, vs));
    gl.attachShader(p, sh(gl.FRAGMENT_SHADER, fs));
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    return p;
  }

  _free() {
    const gl = this.gl;
    for (const m of [...this.meshes, ...this.lines]) {
      gl.deleteVertexArray(m.vao);
      for (const b of m.buffers) gl.deleteBuffer(b);
    }
    this.meshes = [];
    this.lines = [];
  }

  _vao(positions, indices) {
    const gl = this.gl;
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const vb = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, vb);
    gl.bufferData(gl.ARRAY_BUFFER, positions, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(this.loc.pos);
    gl.vertexAttribPointer(this.loc.pos, 3, gl.FLOAT, false, 0, 0);
    const buffers = [vb];
    if (indices) {
      const ib = gl.createBuffer();
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ib);
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, indices, gl.STATIC_DRAW);
      buffers.push(ib);
    }
    gl.bindVertexArray(null);
    return { vao, buffers };
  }

  // bodies: [{ points, tris, color }], edges: [{ open, nm, flip }] (flat
  // segment arrays). fit: move the camera to the model.
  setModel(bodies, edges, fit = true) {
    this._free();
    let lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
    for (const b of bodies) {
      const p = b.points;
      for (let i = 0; i < p.length; i += 3) {
        for (let k = 0; k < 3; k++) {
          if (p[i + k] < lo[k]) lo[k] = p[i + k];
          if (p[i + k] > hi[k]) hi[k] = p[i + k];
        }
      }
    }
    if (fit && lo[0] <= hi[0]) {
      this.center = lo.map((v, k) => (v + hi[k]) / 2);
      this.radius = Math.max(1e-9, Math.hypot(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) / 2);
      this.dist = this.radius * 2.6;
      this.pan = [0, 0];
    }
    // Points relative to the centre: float32 keeps the precision far from
    // the origin.
    const c = this.center;
    const rel = (p) => {
      const out = new Float32Array(p.length);
      for (let i = 0; i < p.length; i += 3) {
        out[i] = p[i] - c[0];
        out[i + 1] = p[i + 1] - c[1];
        out[i + 2] = p[i + 2] - c[2];
      }
      return out;
    };
    for (const b of bodies) {
      const m = this._vao(rel(b.points), b.tris);
      this.meshes.push({ ...m, count: b.tris.length, color: hex(b.color), visible: b.visible !== false });
    }
    for (const e of edges || []) {
      for (const key of ["open", "nm", "flip"]) {
        if (e[key] && e[key].length) {
          const m = this._vao(rel(e[key]), null);
          this.lines.push({ ...m, count: e[key].length / 3, color: hex(COLORS[key]), key });
        }
      }
    }
    this.redraw();
  }

  fit() {
    this.dist = this.radius * 2.6;
    this.pan = [0, 0];
    this.redraw();
  }

  redraw() {
    this._dirty = true;
  }

  _matrices() {
    const w = this.canvas.clientWidth, h = this.canvas.clientHeight;
    const aspect = w / Math.max(1, h);
    const near = this.dist / 100, far = this.dist + this.radius * 4;
    const f = 1 / Math.tan((40 * Math.PI) / 360);
    const P = [f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) / (near - far), -1, 0, 0, (2 * far * near) / (near - far), 0];
    // View: Z up; turn by yaw around Z and pitch around X.
    const cy = Math.cos(this.yaw), sy = Math.sin(this.yaw), cp = Math.cos(this.pitch), sp = Math.sin(this.pitch);
    // Camera axes (right, up, back) in world coordinates.
    const right = [cy, sy, 0];
    // From the target to the eye: yaw 0 looks from -Y, a positive pitch
    // looks from above.
    const back = [sy * cp, -cy * cp, sp];
    const up = [back[1] * right[2] - back[2] * right[1], back[2] * right[0] - back[0] * right[2], back[0] * right[1] - back[1] * right[0]];
    const t = [-this.pan[0], -this.pan[1], -this.dist];
    const MV = [
      right[0], up[0], back[0], 0,
      right[1], up[1], back[1], 0,
      right[2], up[2], back[2], 0,
      t[0], t[1], t[2], 1,
    ];
    return { P, MV, MVP: mul4(P, MV) };
  }

  _draw() {
    this._dirty = false;
    const gl = this.gl;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.round(this.canvas.clientWidth * dpr), h = Math.round(this.canvas.clientHeight * dpr);
    if (this.canvas.width !== w || this.canvas.height !== h) {
      this.canvas.width = w;
      this.canvas.height = h;
    }
    gl.viewport(0, 0, w, h);
    gl.clearColor(0.13, 0.15, 0.19, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);
    gl.useProgram(this.prog);
    const { MV, MVP } = this._matrices();
    gl.uniformMatrix4fv(this.loc.mvp, false, MVP);
    gl.uniformMatrix4fv(this.loc.mv, false, MV);
    gl.enable(gl.POLYGON_OFFSET_FILL);
    gl.polygonOffset(1.5, 2);
    gl.uniform1f(this.loc.lit, 1);
    for (const m of this.meshes) {
      if (!m.visible) continue;
      gl.uniform3fv(this.loc.color, m.color);
      gl.bindVertexArray(m.vao);
      gl.drawElements(gl.TRIANGLES, m.count, gl.UNSIGNED_INT, 0);
    }
    gl.disable(gl.POLYGON_OFFSET_FILL);
    gl.uniform1f(this.loc.lit, 0);
    for (const l of this.lines) {
      if (!this.show[l.key]) continue;
      gl.uniform3fv(this.loc.color, l.color);
      gl.bindVertexArray(l.vao);
      gl.drawArrays(gl.LINES, 0, l.count);
    }
    gl.bindVertexArray(null);
  }

  _input() {
    const el = this.canvas;
    const pts = new Map();
    let last = null;
    let lastTap = 0;
    const turn = (dx, dy) => {
      this.yaw -= dx * 0.008;
      this.pitch = Math.max(-1.55, Math.min(1.55, this.pitch + dy * 0.008));
      this.redraw();
    };
    const move = (dx, dy) => {
      const k = (this.dist * 0.75) / Math.max(1, el.clientHeight);
      this.pan[0] -= dx * k;
      this.pan[1] += dy * k;
      this.redraw();
    };
    const zoom = (f) => {
      this.dist = Math.max(this.radius * 0.02, Math.min(this.radius * 50, this.dist * f));
      this.redraw();
    };
    const two = () => {
      const [a, b] = [...pts.values()];
      return { d: Math.hypot(a.x - b.x, a.y - b.y), x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
    };
    el.addEventListener("pointerdown", (e) => {
      el.setPointerCapture(e.pointerId);
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY, button: e.button });
      last = pts.size === 2 ? two() : { x: e.clientX, y: e.clientY };
      if (e.pointerType === "touch" && pts.size === 1) {
        const now = performance.now();
        if (now - lastTap < 300) this.fit();
        lastTap = now;
      }
    });
    el.addEventListener("pointermove", (e) => {
      const p = pts.get(e.pointerId);
      if (!p) return;
      p.x = e.clientX;
      p.y = e.clientY;
      if (pts.size === 2) {
        const n = two();
        if (last && last.d) {
          zoom(last.d / Math.max(1, n.d));
          move(n.x - last.x, n.y - last.y);
        }
        last = n;
      } else if (pts.size === 1 && last) {
        const dx = e.clientX - last.x, dy = e.clientY - last.y;
        if (p.button === 2 || p.button === 1 || e.shiftKey) move(dx, dy);
        else turn(dx, dy);
        last = { x: e.clientX, y: e.clientY };
      }
    });
    const up = (e) => {
      pts.delete(e.pointerId);
      const rest = [...pts.values()];
      last = rest.length === 1 ? { x: rest[0].x, y: rest[0].y } : rest.length === 2 ? two() : null;
    };
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
    el.addEventListener("contextmenu", (e) => e.preventDefault());
    el.addEventListener("wheel", (e) => {
      e.preventDefault();
      zoom(Math.exp(e.deltaY * 0.0015));
    }, { passive: false });
    el.addEventListener("dblclick", () => this.fit());
  }
}

function mul4(a, b) {
  // Column-major 4x4: a · b.
  const r = new Float32Array(16);
  for (let c = 0; c < 4; c++) {
    for (let rr = 0; rr < 4; rr++) {
      let s = 0;
      for (let k = 0; k < 4; k++) s += a[k * 4 + rr] * b[c * 4 + k];
      r[c * 4 + rr] = s;
    }
  }
  return r;
}
