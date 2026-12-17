// MeshFix Web: the mesh file formats (read and write) and ZIP archives.
//
// This module has no DOM code: the tests run it in Node.
//
// A model is { bodies: [{ name, points: Float64Array, tris: Uint32Array }],
// unit: metres per file unit, or null when the file gives no unit }.
// Each reader joins equal points (an STL file has a copy of each point for
// each triangle).

export const MESH_SUFFIXES = [".stl", ".obj", ".ply", ".off", ".3mf", ".glb", ".gltf"];
export const ARCHIVE_SUFFIXES = [".zip"];
export const EXPORTS = {
  stl: { suffix: ".stl", label: "STL (binary)", mime: "model/stl" },
  "3mf": { suffix: ".3mf", label: "3MF (bodies as objects, mm)", mime: "model/3mf" },
  obj: { suffix: ".obj", label: "OBJ (bodies as objects)", mime: "model/obj" },
};

const td = new TextDecoder("utf-8");
const te = new TextEncoder();

export function suffixOf(name) {
  const i = name.lastIndexOf(".");
  return i < 0 ? "" : name.slice(i).toLowerCase();
}

export function stemOf(name) {
  const base = name.split(/[\\/]/).pop();
  const i = base.lastIndexOf(".");
  return i <= 0 ? base : base.slice(0, i);
}

// ------------------------------------------------------------ the bodies
// A builder of one body: add points and triangles, equal points join.
class BodyBuilder {
  constructor(name) {
    this.name = name;
    this.map = new Map();
    this.pts = [];
    this.tris = [];
  }
  point(x, y, z) {
    const key = x + "," + y + "," + z;
    let i = this.map.get(key);
    if (i === undefined) {
      i = this.pts.length / 3;
      this.map.set(key, i);
      this.pts.push(x, y, z);
    }
    return i;
  }
  tri(a, b, c) {
    if (a !== b && b !== c && a !== c) this.tris.push(a, b, c);
  }
  // A polygon of point indices: a fan of triangles.
  poly(ids) {
    for (let k = 1; k + 1 < ids.length; k++) this.tri(ids[0], ids[k], ids[k + 1]);
  }
  done() {
    return { name: this.name, points: Float64Array.from(this.pts), tris: Uint32Array.from(this.tris) };
  }
}

// A body from indexed points: only the points that the triangles use, and
// equal points joined.
function bodyFrom(name, coords, faces, matrix = null) {
  const b = new BodyBuilder(name);
  const remap = new Map();
  const id = (i) => {
    let j = remap.get(i);
    if (j === undefined) {
      let x = coords[3 * i], y = coords[3 * i + 1], z = coords[3 * i + 2];
      if (matrix) [x, y, z] = apply(matrix, x, y, z);
      j = b.point(x, y, z);
      remap.set(i, j);
    }
    return j;
  };
  for (const f of faces) b.poly(f.map(id));
  return b.done();
}

// A 4x4 matrix as 12 numbers, column vectors: [m00 m01 m02 m10 … m23] with
// x' = m00 x + m01 y + m02 z + m03 (row major, 3 rows of 4).
function apply(m, x, y, z) {
  return [
    m[0] * x + m[1] * y + m[2] * z + m[3],
    m[4] * x + m[5] * y + m[6] * z + m[7],
    m[8] * x + m[9] * y + m[10] * z + m[11],
  ];
}

function mul(a, b) {
  // (a · b) for two 3x4 affine matrices (row major).
  const r = new Array(12);
  for (let i = 0; i < 3; i++) {
    for (let j = 0; j < 4; j++) {
      r[4 * i + j] = a[4 * i] * b[j] + a[4 * i + 1] * b[4 + j] + a[4 * i + 2] * b[8 + j] + (j === 3 ? a[4 * i + 3] : 0);
    }
  }
  return r;
}

const IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0];

// ------------------------------------------------------------------ STL
export function readSTL(buf, name) {
  const bytes = new Uint8Array(buf);
  const dv = new DataView(buf);
  const head = td.decode(bytes.subarray(0, Math.min(bytes.length, 512))).trimStart();
  const n = bytes.length >= 84 ? dv.getUint32(80, true) : -1;
  const binary = n >= 0 && 84 + 50 * n === bytes.length;
  if (!binary && head.startsWith("solid")) return readSTLAscii(td.decode(bytes), name);
  if (n < 0 || 84 + 50 * n > bytes.length) throw new Error("not an STL file");
  const b = new BodyBuilder(name);
  for (let i = 0, o = 84; i < n; i++, o += 50) {
    const v = [];
    for (let k = 0; k < 3; k++) {
      const p = o + 12 + 12 * k;
      v.push(b.point(dv.getFloat32(p, true), dv.getFloat32(p + 4, true), dv.getFloat32(p + 8, true)));
    }
    b.tri(v[0], v[1], v[2]);
  }
  return { bodies: [b.done()], unit: null };
}

function readSTLAscii(text, name) {
  // Each «solid» is a body (an ASCII STL can have several).
  const bodies = [];
  let b = null;
  let v = [];
  const re = /^\s*(solid|vertex|endloop|endsolid)\b(.*)$/gm;
  let m;
  while ((m = re.exec(text))) {
    const key = m[1];
    if (key === "solid") {
      b = new BodyBuilder(m[2].trim() || name);
    } else if (key === "vertex") {
      if (!b) b = new BodyBuilder(name);
      const c = m[2].trim().split(/\s+/).map(Number);
      v.push(b.point(c[0], c[1], c[2]));
    } else if (key === "endloop") {
      if (v.length >= 3) b.poly(v);
      v = [];
    } else if (key === "endsolid" && b) {
      bodies.push(b.done());
      b = null;
    }
  }
  if (b) bodies.push(b.done());
  if (!bodies.length) throw new Error("not an STL file");
  if (bodies.length === 1) bodies[0].name = name;
  return { bodies, unit: null };
}

// ------------------------------------------------------------------ OBJ
export function readOBJ(buf, name) {
  const text = typeof buf === "string" ? buf : td.decode(buf);
  const coords = [];
  const groups = [];
  let cur = null;
  const group = (n) => {
    cur = { name: n, faces: [] };
    groups.push(cur);
  };
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line[0] === "#") continue;
    const parts = line.split(/\s+/);
    const key = parts[0];
    if (key === "v") {
      coords.push(+parts[1], +parts[2], +parts[3]);
    } else if (key === "o" || key === "g") {
      const n = parts.slice(1).join(" ") || name;
      if (!cur || cur.faces.length) group(n);
      else cur.name = n;
    } else if (key === "f") {
      if (!cur) group(name);
      const nv = coords.length / 3;
      cur.faces.push(parts.slice(1).map((p) => {
        const i = parseInt(p.split("/")[0], 10);
        return i < 0 ? nv + i : i - 1;
      }));
    }
  }
  const used = groups.filter((g) => g.faces.length);
  if (!used.length) throw new Error("the OBJ file has no faces");
  const bodies = used.map((g) => bodyFrom(used.length === 1 ? name : g.name, coords, g.faces));
  return { bodies, unit: null };
}

// ------------------------------------------------------------------ PLY
const PLY_TYPES = {
  char: ["Int8", 1], int8: ["Int8", 1], uchar: ["Uint8", 1], uint8: ["Uint8", 1],
  short: ["Int16", 2], int16: ["Int16", 2], ushort: ["Uint16", 2], uint16: ["Uint16", 2],
  int: ["Int32", 4], int32: ["Int32", 4], uint: ["Uint32", 4], uint32: ["Uint32", 4],
  float: ["Float32", 4], float32: ["Float32", 4], double: ["Float64", 8], float64: ["Float64", 8],
};

export function readPLY(buf, name) {
  const bytes = new Uint8Array(buf);
  const end = indexOfBytes(bytes, te.encode("end_header"));
  if (td.decode(bytes.subarray(0, 3)) !== "ply" || end < 0) throw new Error("not a PLY file");
  let body = end + "end_header".length;
  if (bytes[body] === 13) body++;
  if (bytes[body] === 10) body++;
  const header = td.decode(bytes.subarray(0, end)).split(/\r?\n/);
  let format = "ascii";
  const elements = [];
  for (const line of header) {
    const p = line.trim().split(/\s+/);
    if (p[0] === "format") format = p[1];
    else if (p[0] === "element") elements.push({ name: p[1], count: +p[2], props: [] });
    else if (p[0] === "property" && elements.length) {
      const el = elements[elements.length - 1];
      if (p[1] === "list") el.props.push({ name: p[4], list: true, countType: p[2], type: p[3] });
      else el.props.push({ name: p[2], type: p[1] });
    }
  }
  const coords = [];
  const faces = [];
  if (format === "ascii") {
    const tokens = td.decode(bytes.subarray(body)).trim().split(/\s+/);
    let t = 0;
    for (const el of elements) {
      for (let i = 0; i < el.count; i++) {
        const row = {};
        for (const pr of el.props) {
          if (pr.list) {
            const n = +tokens[t++];
            row[pr.name] = tokens.slice(t, t + n).map(Number);
            t += n;
          } else row[pr.name] = +tokens[t++];
        }
        take(el, row, coords, faces);
      }
    }
  } else {
    const little = format === "binary_little_endian";
    const dv = new DataView(buf);
    let o = body;
    const read = (type) => {
      const [fn, size] = PLY_TYPES[type] || [];
      if (!fn) throw new Error("PLY: unknown type " + type);
      const v = dv["get" + fn](o, little);
      o += size;
      return v;
    };
    for (const el of elements) {
      for (let i = 0; i < el.count; i++) {
        const row = {};
        for (const pr of el.props) {
          if (pr.list) {
            const n = read(pr.countType);
            const a = new Array(n);
            for (let k = 0; k < n; k++) a[k] = read(pr.type);
            row[pr.name] = a;
          } else row[pr.name] = read(pr.type);
        }
        take(el, row, coords, faces);
      }
    }
  }
  if (!faces.length) throw new Error("the PLY file has no faces");
  return { bodies: [bodyFrom(name, coords, faces)], unit: null };
}

function take(el, row, coords, faces) {
  if (el.name === "vertex") coords.push(row.x, row.y, row.z);
  else if (el.name === "face") {
    const f = row.vertex_indices || row.vertex_index;
    if (f) faces.push(f);
  }
}

function indexOfBytes(hay, needle) {
  outer: for (let i = 0; i + needle.length <= Math.min(hay.length, 65536); i++) {
    for (let k = 0; k < needle.length; k++) if (hay[i + k] !== needle[k]) continue outer;
    return i;
  }
  return -1;
}

// ------------------------------------------------------------------ OFF
export function readOFF(buf, name) {
  const text = td.decode(buf).replace(/#.*$/gm, "");
  const tok = text.trim().split(/\s+/);
  let t = 0;
  if (!/OFF$/.test(tok[t])) throw new Error("not an OFF file");
  t++;
  const nv = +tok[t++], nf = +tok[t++];
  t++;
  const coords = [];
  for (let i = 0; i < nv; i++) coords.push(+tok[t++], +tok[t++], +tok[t++]);
  const faces = [];
  for (let i = 0; i < nf; i++) {
    const n = +tok[t++];
    faces.push(tok.slice(t, t + n).map(Number));
    t += n;
  }
  return { bodies: [bodyFrom(name, coords, faces)], unit: null };
}

// ------------------------------------------------------------------ 3MF
const UNITS_3MF = { micron: 1e-6, millimeter: 1e-3, centimeter: 1e-2, inch: 0.0254, foot: 0.3048, meter: 1 };

function attrs(tag) {
  const out = {};
  const re = /([\w:]+)\s*=\s*"([^"]*)"/g;
  let m;
  while ((m = re.exec(tag))) out[m[1].replace(/^.*:/, "")] = m[2];
  return out;
}

function matrix3mf(text) {
  if (!text) return IDENTITY;
  const v = text.trim().split(/\s+/).map(Number);
  // 3MF: m00 m01 m02 m10 m11 m12 m20 m21 m22 m30 m31 m32, row vectors.
  return [v[0], v[3], v[6], v[9], v[1], v[4], v[7], v[10], v[2], v[5], v[8], v[11]];
}

export async function read3MF(buf, name) {
  const files = await unzip(buf);
  const modelPath = Object.keys(files).find((k) => /\.model$/i.test(k) && /^3d\//i.test(k)) ||
    Object.keys(files).find((k) => /\.model$/i.test(k));
  if (!modelPath) throw new Error("the 3MF file has no 3D model");
  const xml = td.decode(await files[modelPath]());
  const unitName = (/<model\b[^>]*\bunit\s*=\s*"([^"]+)"/.exec(xml) || [])[1] || "millimeter";
  const objects = new Map();
  const objRe = /<object\b([^>]*)>([\s\S]*?)<\/object>/g;
  let m;
  while ((m = objRe.exec(xml))) {
    const a = attrs(m[1]);
    const inner = m[2];
    const o = { name: a.name || "", coords: null, faces: null, components: [] };
    if (/<mesh\b/.test(inner)) {
      const coords = [];
      const vre = /<vertex\b([^>]*)\/?>/g;
      let v;
      while ((v = vre.exec(inner))) {
        const p = attrs(v[1]);
        coords.push(+p.x, +p.y, +p.z);
      }
      const faces = [];
      const tre = /<triangle\b([^>]*)\/?>/g;
      while ((v = tre.exec(inner))) {
        const p = attrs(v[1]);
        faces.push([+p.v1, +p.v2, +p.v3]);
      }
      o.coords = coords;
      o.faces = faces;
    }
    const cre = /<component\b([^>]*)\/?>/g;
    let c;
    while ((c = cre.exec(inner))) {
      const p = attrs(c[1]);
      o.components.push({ id: p.objectid, matrix: matrix3mf(p.transform) });
    }
    objects.set(a.id, o);
  }
  const bodies = [];
  const emit = (id, mat, label, depth = 0) => {
    const o = objects.get(id);
    if (!o || depth > 16) return;
    if (o.coords && o.faces.length) bodies.push(bodyFrom(label || o.name || name, o.coords, o.faces, mat));
    for (const c of o.components) emit(c.id, mul(mat, c.matrix), o.components.length > 1 ? "" : label || o.name, depth + 1);
  };
  const itemRe = /<item\b([^>]*)\/?>/g;
  let items = 0;
  while ((m = itemRe.exec(xml))) {
    const a = attrs(m[1]);
    emit(a.objectid, matrix3mf(a.transform), "");
    items++;
  }
  if (!items) for (const id of objects.keys()) emit(id, IDENTITY, "");
  if (!bodies.length) throw new Error("the 3MF file has no triangles");
  bodies.forEach((b, i) => { if (!b.name) b.name = bodies.length > 1 ? `${name} ${i + 1}` : name; });
  return { bodies, unit: UNITS_3MF[unitName] ?? 1e-3 };
}

// ------------------------------------------------------------- glTF, GLB
const GL_COMPONENT = { 5120: Int8Array, 5121: Uint8Array, 5122: Int16Array, 5123: Uint16Array, 5125: Uint32Array, 5126: Float32Array };
const GL_SIZE = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4, MAT4: 16 };

export async function readGLTF(buf, name, resolve = null) {
  const bytes = new Uint8Array(buf);
  let json, bin = null;
  if (td.decode(bytes.subarray(0, 4)) === "glTF") {
    const dv = new DataView(buf);
    let o = 12;
    while (o + 8 <= bytes.length) {
      const len = dv.getUint32(o, true), type = dv.getUint32(o + 4, true);
      const chunk = bytes.subarray(o + 8, o + 8 + len);
      if (type === 0x4e4f534a) json = JSON.parse(td.decode(chunk));
      else if (type === 0x004e4942) bin = chunk;
      o += 8 + len;
    }
  } else json = JSON.parse(td.decode(bytes));
  if (!json) throw new Error("not a glTF file");
  const buffers = [];
  for (const [i, b] of (json.buffers || []).entries()) {
    if (!b.uri) buffers[i] = bin;
    else if (b.uri.startsWith("data:")) buffers[i] = base64(b.uri.slice(b.uri.indexOf(",") + 1));
    else if (resolve) buffers[i] = new Uint8Array(await resolve(decodeURIComponent(b.uri)));
    else throw new Error(`the glTF file needs ${b.uri}: open it in a ZIP archive with that file`);
  }
  const accessor = (k) => {
    const a = json.accessors[k];
    const view = json.bufferViews[a.bufferView];
    const T = GL_COMPONENT[a.componentType];
    const n = a.count * GL_SIZE[a.type];
    const src = buffers[view.buffer];
    const start = (view.byteOffset || 0) + (a.byteOffset || 0);
    const stride = view.byteStride || 0;
    const size = GL_SIZE[a.type] * T.BYTES_PER_ELEMENT;
    const out = new T(n);
    const dv = new DataView(src.buffer, src.byteOffset, src.byteLength);
    const get = { 1: (o) => (T === Int8Array ? dv.getInt8(o) : dv.getUint8(o)), 2: (o) => (T === Int16Array ? dv.getInt16(o, true) : dv.getUint16(o, true)), 4: (o) => (T === Float32Array ? dv.getFloat32(o, true) : dv.getUint32(o, true)) }[T.BYTES_PER_ELEMENT];
    const per = GL_SIZE[a.type];
    for (let i = 0; i < a.count; i++) {
      const base = start + i * (stride || size);
      for (let c = 0; c < per; c++) out[i * per + c] = get(base + c * T.BYTES_PER_ELEMENT);
    }
    return out;
  };
  const bodies = [];
  const node = (k, parent, depth = 0) => {
    const n = json.nodes[k];
    if (depth > 64) return;
    const mat = mul(parent, nodeMatrix(n));
    if (n.mesh !== undefined) {
      const mesh = json.meshes[n.mesh];
      const coords = [];
      const faces = [];
      for (const p of mesh.primitives) {
        if ((p.mode ?? 4) !== 4 || p.attributes.POSITION === undefined) continue;
        const base = coords.length / 3;
        const pos = accessor(p.attributes.POSITION);
        for (const x of pos) coords.push(x);
        const count = pos.length / 3;
        const idx = p.indices !== undefined ? accessor(p.indices) : Array.from({ length: count }, (_, i) => i);
        for (let i = 0; i + 2 < idx.length; i += 3) faces.push([base + idx[i], base + idx[i + 1], base + idx[i + 2]]);
      }
      if (faces.length) bodies.push(bodyFrom(n.name || mesh.name || name, coords, faces, mat));
    }
    for (const c of n.children || []) node(c, mat, depth + 1);
  };
  const scene = (json.scenes || [])[json.scene || 0];
  const roots = scene ? scene.nodes : (json.nodes || []).map((_, i) => i);
  for (const r of roots) node(r, IDENTITY);
  if (!bodies.length) throw new Error("the glTF file has no triangles");
  if (bodies.length === 1) bodies[0].name = name;
  return { bodies, unit: 1.0 };
}

function nodeMatrix(n) {
  if (n.matrix) {
    const m = n.matrix; // column major 4x4
    return [m[0], m[4], m[8], m[12], m[1], m[5], m[9], m[13], m[2], m[6], m[10], m[14]];
  }
  const [x, y, z, w] = n.rotation || [0, 0, 0, 1];
  const [sx, sy, sz] = n.scale || [1, 1, 1];
  const [tx, ty, tz] = n.translation || [0, 0, 0];
  return [
    (1 - 2 * (y * y + z * z)) * sx, 2 * (x * y - z * w) * sy, 2 * (x * z + y * w) * sz, tx,
    2 * (x * y + z * w) * sx, (1 - 2 * (x * x + z * z)) * sy, 2 * (y * z - x * w) * sz, ty,
    2 * (x * z - y * w) * sx, 2 * (y * z + x * w) * sy, (1 - 2 * (x * x + y * y)) * sz, tz,
  ];
}

function base64(s) {
  const bin = atob(s);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

// ------------------------------------------------------------------ ZIP
// unzip(buf) → { name: async () => ArrayBuffer } for each file (not the
// folders). Methods: stored (0) and deflate (8). No ZIP64.
export async function unzip(buf) {
  const bytes = new Uint8Array(buf);
  const dv = new DataView(buf);
  let eocd = -1;
  for (let i = bytes.length - 22; i >= Math.max(0, bytes.length - 65557); i--) {
    if (dv.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
  }
  if (eocd < 0) throw new Error("not a ZIP archive");
  const count = dv.getUint16(eocd + 10, true);
  let o = dv.getUint32(eocd + 16, true);
  const out = {};
  for (let i = 0; i < count; i++) {
    if (dv.getUint32(o, true) !== 0x02014b50) throw new Error("a broken ZIP archive");
    const method = dv.getUint16(o + 10, true);
    const csize = dv.getUint32(o + 20, true);
    const nlen = dv.getUint16(o + 28, true), xlen = dv.getUint16(o + 30, true), clen = dv.getUint16(o + 32, true);
    const local = dv.getUint32(o + 42, true);
    const flags = dv.getUint16(o + 8, true);
    const raw = bytes.subarray(o + 46, o + 46 + nlen);
    const name = (flags & 0x800 ? td : new TextDecoder("utf-8")).decode(raw).replace(/\\/g, "/");
    o += 46 + nlen + xlen + clen;
    if (name.endsWith("/")) continue;
    const lstart = local + 30 + dv.getUint16(local + 26, true) + dv.getUint16(local + 28, true);
    const data = bytes.subarray(lstart, lstart + csize);
    out[name] = async () => {
      if (method === 0) return data.slice().buffer;
      if (method === 8) return inflate(data);
      throw new Error(`${name}: ZIP method ${method} is not supported`);
    };
  }
  return out;
}

async function inflate(data) {
  const ds = new DecompressionStream("deflate-raw");
  const stream = new Blob([data]).stream().pipeThrough(ds);
  return new Response(stream).arrayBuffer();
}

const CRC = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();

function crc32(bytes) {
  let c = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) c = CRC[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

async function deflate(bytes) {
  const stream = new Blob([bytes]).stream().pipeThrough(new CompressionStream("deflate-raw"));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

// zip([[name, Uint8Array]]) → Uint8Array of a ZIP archive (deflate).
export async function zip(entries) {
  const parts = [];
  const central = [];
  let offset = 0;
  for (const [name, data] of entries) {
    const nameBytes = te.encode(name);
    const comp = await deflate(data);
    const crc = crc32(data);
    const head = new Uint8Array(30 + nameBytes.length);
    const h = new DataView(head.buffer);
    h.setUint32(0, 0x04034b50, true); h.setUint16(4, 20, true); h.setUint16(6, 0x800, true);
    h.setUint16(8, 8, true); h.setUint32(14, crc, true); h.setUint32(18, comp.length, true);
    h.setUint32(22, data.length, true); h.setUint16(26, nameBytes.length, true);
    head.set(nameBytes, 30);
    const cen = new Uint8Array(46 + nameBytes.length);
    const c = new DataView(cen.buffer);
    c.setUint32(0, 0x02014b50, true); c.setUint16(4, 20, true); c.setUint16(6, 20, true);
    c.setUint16(8, 0x800, true); c.setUint16(10, 8, true); c.setUint32(16, crc, true);
    c.setUint32(20, comp.length, true); c.setUint32(24, data.length, true);
    c.setUint16(28, nameBytes.length, true); c.setUint32(42, offset, true);
    cen.set(nameBytes, 46);
    parts.push(head, comp);
    central.push(cen);
    offset += head.length + comp.length;
  }
  const csize = central.reduce((s, c) => s + c.length, 0);
  const end = new Uint8Array(22);
  const e = new DataView(end.buffer);
  e.setUint32(0, 0x06054b50, true); e.setUint16(8, entries.length, true);
  e.setUint16(10, entries.length, true); e.setUint32(12, csize, true); e.setUint32(16, offset, true);
  const all = [...parts, ...central, end];
  const out = new Uint8Array(all.reduce((s, p) => s + p.length, 0));
  let o = 0;
  for (const p of all) { out.set(p, o); o += p.length; }
  return out;
}

// ------------------------------------------------------------ open files
// Reads one file of a known type. resolve(name) gives another file next
// to it (a ZIP archive: the .bin of a glTF file).
export async function readMesh(buf, fileName, resolve = null) {
  const name = stemOf(fileName);
  switch (suffixOf(fileName)) {
    case ".stl": return readSTL(buf, name);
    case ".obj": return readOBJ(buf, name);
    case ".ply": return readPLY(buf, name);
    case ".off": return readOFF(buf, name);
    case ".3mf": return read3MF(buf, name);
    case ".glb":
    case ".gltf": return readGLTF(buf, name, resolve);
    default: throw new Error(`${fileName}: an unknown file type`);
  }
}

function hidden(path) {
  return path.split("/").some((p) => p === "__MACOSX" || (p.startsWith(".") && p !== "." && p !== ".."));
}

// The body names of the mesh files of an archive: the file name; when two
// files have the same name, also the folder («left/wing»).
function zipNames(paths) {
  const stems = paths.map((p) => stemOf(p).toLowerCase());
  return paths.map((p, i) => (stems.filter((s) => s === stems[i]).length > 1 ? p.replace(/\.[^./]*$/, "") : stemOf(p)));
}

// openFiles([{ name, buffer }], progress) → { bodies, unit, opened,
// skipped, failed }. A ZIP archive gives each mesh file in it; the other
// files of the archive are skipped. A mesh file of an archive that does
// not read goes to `failed`, the others open. A file that the user chose
// and that does not read is an error.
export async function openFiles(files, progress = () => {}) {
  const bodies = [];
  const skipped = [];
  const failed = [];
  let unit;
  let opened = 0;
  const add = (model, nameOverride) => {
    if (unit === undefined) unit = model.unit;
    const k = unit && model.unit ? model.unit / unit : 1;
    for (const b of model.bodies) {
      if (k !== 1) b.points = b.points.map((x) => x * k);
      if (nameOverride && model.bodies.length === 1) b.name = nameOverride;
      bodies.push(b);
    }
    opened++;
  };
  for (const f of files) {
    if (ARCHIVE_SUFFIXES.includes(suffixOf(f.name))) {
      progress(f.name);
      const entries = await unzip(f.buffer);
      const paths = Object.keys(entries).filter((p) => !hidden(p)).sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase()));
      const meshes = paths.filter((p) => MESH_SUFFIXES.includes(suffixOf(p)) && !p.split("/").includes(".."));
      for (const p of paths) if (!meshes.includes(p)) skipped.push(`${f.name}/${p}`);
      const names = zipNames(meshes);
      for (const [i, p] of meshes.entries()) {
        progress(`${f.name}: ${p}`);
        const dir = p.includes("/") ? p.slice(0, p.lastIndexOf("/") + 1) : "";
        const resolve = async (rel) => {
          const key = (dir + rel).replace(/\/\.\//g, "/");
          if (!entries[key]) throw new Error(`${rel} is not in the archive`);
          return entries[key]();
        };
        try {
          add(await readMesh(await entries[p](), p, resolve), names[i]);
        } catch (e) {
          failed.push(`${p} (${e.message})`);
        }
      }
      if (!meshes.length) throw new Error(`${f.name} has no mesh file that the program can open.`);
    } else {
      progress(f.name);
      add(await readMesh(f.buffer, f.name), null);
    }
  }
  if (!bodies.length) throw new Error(failed[0] || "No mesh to open.");
  return { bodies, unit: unit ?? null, opened, skipped, failed };
}

// ---------------------------------------------------------------- write
export function writeSTL(bodies) {
  const n = bodies.reduce((s, b) => s + b.tris.length / 3, 0);
  const buf = new ArrayBuffer(84 + 50 * n);
  const dv = new DataView(buf);
  te.encodeInto("MeshFix Web binary STL", new Uint8Array(buf, 0, 80));
  dv.setUint32(80, n, true);
  let o = 84;
  for (const b of bodies) {
    const p = b.points, t = b.tris;
    for (let f = 0; f < t.length; f += 3) {
      const a = 3 * t[f], c = 3 * t[f + 1], d = 3 * t[f + 2];
      const ux = p[c] - p[a], uy = p[c + 1] - p[a + 1], uz = p[c + 2] - p[a + 2];
      const vx = p[d] - p[a], vy = p[d + 1] - p[a + 1], vz = p[d + 2] - p[a + 2];
      let nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
      const l = Math.hypot(nx, ny, nz) || 1;
      dv.setFloat32(o, nx / l, true); dv.setFloat32(o + 4, ny / l, true); dv.setFloat32(o + 8, nz / l, true);
      for (let k = 0; k < 3; k++) {
        const q = 3 * t[f + k];
        dv.setFloat32(o + 12 + 12 * k, p[q], true);
        dv.setFloat32(o + 16 + 12 * k, p[q + 1], true);
        dv.setFloat32(o + 20 + 12 * k, p[q + 2], true);
      }
      o += 50;
    }
  }
  return new Uint8Array(buf);
}

function xmlEsc(s) {
  return String(s).replace(/[<>&"]/g, (c) => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;" })[c]);
}

// 3MF in mm: `mm` = millimetres per point unit.
export async function write3MF(bodies, mm = 1) {
  const parts = ['<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n<resources>\n'];
  bodies.forEach((b, i) => {
    parts.push(`<object id="${i + 1}" name="${xmlEsc(b.name)}" type="model"><mesh><vertices>\n`);
    const p = b.points;
    const rows = [];
    for (let k = 0; k < p.length; k += 3) rows.push(`<vertex x="${+(p[k] * mm).toPrecision(9)}" y="${+(p[k + 1] * mm).toPrecision(9)}" z="${+(p[k + 2] * mm).toPrecision(9)}"/>`);
    parts.push(rows.join("\n"), "\n</vertices><triangles>\n");
    const t = b.tris;
    const tr = [];
    for (let k = 0; k < t.length; k += 3) tr.push(`<triangle v1="${t[k]}" v2="${t[k + 1]}" v3="${t[k + 2]}"/>`);
    parts.push(tr.join("\n"), "\n</triangles></mesh></object>\n");
  });
  parts.push("</resources>\n<build>\n");
  bodies.forEach((_, i) => parts.push(`<item objectid="${i + 1}"/>\n`));
  parts.push("</build>\n</model>\n");
  const types = '<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>\n';
  const rels = '<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>\n';
  return zip([["[Content_Types].xml", te.encode(types)], ["_rels/.rels", te.encode(rels)], ["3D/3dmodel.model", te.encode(parts.join(""))]]);
}

export function writeOBJ(bodies) {
  const out = ["# MeshFix Web\n"];
  let base = 1;
  for (const b of bodies) {
    out.push(`o ${b.name}\n`);
    const p = b.points;
    const rows = [];
    for (let k = 0; k < p.length; k += 3) rows.push(`v ${+p[k].toPrecision(9)} ${+p[k + 1].toPrecision(9)} ${+p[k + 2].toPrecision(9)}`);
    out.push(rows.join("\n"), "\n");
    const t = b.tris;
    const f = [];
    for (let k = 0; k < t.length; k += 3) f.push(`f ${t[k] + base} ${t[k + 1] + base} ${t[k + 2] + base}`);
    out.push(f.join("\n"), "\n");
    base += p.length / 3;
  }
  return te.encode(out.join(""));
}

export async function writeModel(bodies, key, mmPerUnit) {
  if (key === "stl") return writeSTL(bodies);
  if (key === "3mf") return write3MF(bodies, mmPerUnit);
  if (key === "obj") return writeOBJ(bodies);
  throw new Error("no writer " + key);
}

// ----------------------------------------------------------- the check
// The edges of the problem layers for the 3D view: open edges (one face),
// non-manifold edges (more than two faces), flipped edges (two faces with
// the same direction). Each is a flat Float32Array of line segments.
export function problemEdges(body) {
  const t = body.tris;
  const n = body.points.length / 3;
  const map = new Map();
  for (let f = 0; f < t.length; f += 3) {
    for (let k = 0; k < 3; k++) {
      const a = t[f + k], b = t[f + ((k + 1) % 3)];
      const key = a < b ? a * n + b : b * n + a;
      let e = map.get(key);
      if (!e) map.set(key, (e = { a: Math.min(a, b), b: Math.max(a, b), count: 0, fwd: 0 }));
      e.count++;
      if (a < b) e.fwd++;
    }
  }
  const open = [], nm = [], flip = [];
  const p = body.points;
  const seg = (arr, e) => arr.push(p[3 * e.a], p[3 * e.a + 1], p[3 * e.a + 2], p[3 * e.b], p[3 * e.b + 1], p[3 * e.b + 2]);
  for (const e of map.values()) {
    if (e.count === 1) seg(open, e);
    else if (e.count > 2) seg(nm, e);
    else if (e.fwd !== 1) seg(flip, e);
  }
  return { open: Float32Array.from(open), nm: Float32Array.from(nm), flip: Float32Array.from(flip) };
}

// The unit guess of MeshFix Studio (meshfix.check.guess_scale): metres per
// unit and the reason.
export function guessUnit(bodies, given) {
  if (given) return { unit: given, why: "file" };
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
  const span = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]);
  if (span > 30) return { unit: 0.001, why: "size", span };
  if (span < 0.002) return { unit: 1000, why: "size", span };
  return { unit: 1, why: "size", span };
}
