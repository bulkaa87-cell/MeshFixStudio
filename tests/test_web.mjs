// The test of MeshFix Web without a browser (Node 20+):
//
//     python tools/build_web.py
//     node tests/test_web.mjs build/web
//
// 1. The formats: write STL, 3MF, OBJ and read them again (the same counts,
//    the same size, the bodies of 3MF and OBJ).
// 2. A ZIP archive with mesh files of different formats (also a glTF with
//    its .bin in a folder), other files and a broken mesh file.
// 3. The repair in WebAssembly: a cube with a hole and a second cube that
//    crosses it become one closed body, as in MeshFix Studio.

import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import path from "node:path";

const dir = path.resolve(process.argv[2] || "build/web");
const F = await import(pathToFileURL(path.join(dir, "formats.js")).href);
const W = await import(pathToFileURL(path.join(dir, "pkg", "meshfix_wasm.js")).href);
W.initSync({ module: readFileSync(path.join(dir, "pkg", "meshfix_wasm_bg.wasm")) });

const problems = [];
function check(name, ok, detail = "") {
  console.log(`  ${ok ? "ok  " : "FAIL"} ${name}${ok ? "" : "  <- " + JSON.stringify(detail)}`);
  if (!ok) problems.push(name);
}

function cube(s = 10, o = [0, 0, 0], skip = -1) {
  const p = [];
  for (const z of [0, s]) for (const y of [0, s]) for (const x of [0, s]) p.push(x + o[0], y + o[1], z + o[2]);
  // Vertices: 0 (0,0,0) 1 (s,0,0) 2 (0,s,0) 3 (s,s,0) 4..7 the same at z = s.
  const t = [0, 2, 1, 1, 2, 3, 4, 5, 6, 5, 7, 6, 0, 1, 4, 1, 5, 4, 2, 6, 3, 3, 6, 7, 0, 4, 2, 2, 4, 6, 1, 3, 5, 3, 7, 5];
  const tris = [];
  for (let f = 0; f < 12; f++) if (f !== skip) tris.push(t[3 * f], t[3 * f + 1], t[3 * f + 2]);
  return { name: "cube", points: Float64Array.from(p), tris: Uint32Array.from(tris) };
}

const tri = (bodies) => bodies.reduce((s, b) => s + b.tris.length / 3, 0);

console.log("1. formats");
{
  const a = { ...cube(10), name: "left" };
  const b = { ...cube(5, [20, 0, 0]), name: "right" };
  for (const key of Object.keys(F.EXPORTS)) {
    const bytes = await F.writeModel([a, b], key, 1);
    const r = await F.openFiles([{ name: "x" + F.EXPORTS[key].suffix, buffer: bytes.slice().buffer }]);
    const names = r.bodies.map((x) => x.name);
    const n = tri(r.bodies);
    const pts = r.bodies.reduce((s, x) => s + x.points.length / 3, 0);
    const bodiesOk = key === "stl" ? r.bodies.length === 1 : names.join() === "left,right";
    check(`${key}: 24 triangles, 16 points, bodies ${key === "stl" ? "merged" : "kept"}`,
      n === 24 && pts === 16 && bodiesOk, { n, pts, names });
  }
  const r3 = await F.openFiles([{ name: "x.3mf", buffer: (await F.write3MF([a], 1)).slice().buffer }]);
  check("3mf: the unit is mm", r3.unit === 0.001, r3.unit);
  const ascii = "solid one\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid one\n";
  const rs = await F.openFiles([{ name: "a.stl", buffer: new TextEncoder().encode(ascii).buffer }]);
  check("ASCII STL: one triangle", tri(rs.bodies) === 1, tri(rs.bodies));
  const ply = "ply\nformat ascii 1.0\nelement vertex 4\nproperty float x\nproperty float y\nproperty float z\nelement face 2\nproperty list uchar int vertex_indices\nend_header\n0 0 0\n1 0 0\n1 1 0\n0 1 0\n3 0 1 2\n4 0 2 3 3\n";
  const rp = await F.openFiles([{ name: "a.ply", buffer: new TextEncoder().encode(ply).buffer }]);
  check("PLY: a triangle and a quad fan", tri(rp.bodies) === 2, tri(rp.bodies));
}

console.log("2. ZIP archives");
{
  const enc = new TextEncoder();
  const stl = F.writeSTL([cube(10)]);
  const obj = F.writeOBJ([{ ...cube(8), name: "o" }]);
  const m3 = await F.write3MF([{ ...cube(6), name: "inside3mf" }], 1);
  // A glTF file with its .bin next to it, in a folder.
  const c = cube(4);
  const pos = Float32Array.from(c.points);
  const idx = Uint32Array.from(c.tris);
  const bin = new Uint8Array(pos.byteLength + idx.byteLength);
  bin.set(new Uint8Array(pos.buffer), 0);
  bin.set(new Uint8Array(idx.buffer), pos.byteLength);
  const gltf = {
    asset: { version: "2.0" }, scene: 0, scenes: [{ nodes: [0] }], nodes: [{ mesh: 0, translation: [100, 0, 0] }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0 }, indices: 1 }] }],
    buffers: [{ uri: "thing.bin", byteLength: bin.length }],
    bufferViews: [{ buffer: 0, byteOffset: 0, byteLength: pos.byteLength }, { buffer: 0, byteOffset: pos.byteLength, byteLength: idx.byteLength }],
    accessors: [{ bufferView: 0, componentType: 5126, count: 8, type: "VEC3" }, { bufferView: 1, componentType: 5125, count: 36, type: "SCALAR" }],
  };
  const archive = await F.zip([
    ["block.stl", stl],
    ["parts/ball.obj", obj],
    ["parts/plate.3mf", m3],
    ["model/thing.gltf", enc.encode(JSON.stringify(gltf))],
    ["model/thing.bin", bin],
    ["left/wing.stl", stl],
    ["right/wing.stl", stl],
    ["broken.ply", enc.encode("ply\nformat nonsense\n")],
    ["notes.txt", enc.encode("text")],
    ["__MACOSX/._block.stl", enc.encode("junk")],
  ]);
  const seen = [];
  const r = await F.openFiles([{ name: "parts.zip", buffer: archive.slice().buffer }], (w) => seen.push(w));
  const names = r.bodies.map((b) => b.name).sort();
  check("zip: each mesh file a body, two «wing» with their folders",
    names.join() === "ball,block,left/wing,plate,right/wing,thing", names);
  check("zip: other files skipped, system files not listed",
    r.skipped.join() === "parts.zip/model/thing.bin,parts.zip/notes.txt", r.skipped);
  check("zip: the broken file in «failed», the others open",
    r.failed.length === 1 && r.failed[0].startsWith("broken.ply") && r.opened === 6, r.failed);
  check("zip: a progress text for each mesh file", seen.length >= 7, seen);
  const thing = r.bodies.find((b) => b.name === "thing");
  check("zip: the glTF reads its .bin and its node transform",
    thing && thing.tris.length === 36 && Math.min(...thing.points.filter((_, i) => i % 3 === 0)) === 100);
  let err = "";
  try {
    await F.openFiles([{ name: "empty.zip", buffer: (await F.zip([["readme.txt", enc.encode("x")]])).slice().buffer }]);
  } catch (e) { err = e.message; }
  check("zip: no mesh file gives an error", err.includes("empty.zip"), err);
}

console.log("3. the repair (WebAssembly)");
{
  const holed = cube(10, [0, 0, 0], 3);
  const other = cube(10, [5, 5, 5]);
  const n0 = holed.points.length / 3;
  const points = Float64Array.from([...holed.points, ...other.points]);
  const tris = Uint32Array.from([...holed.tris, ...Array.from(other.tris, (i) => i + n0)]);
  const before = JSON.parse(W.check(points, tris));
  check("check: the hole is open edges, two parts",
    before.open_edges === 3 && before.n_regions === 2, before);
  const steps = [];
  const r = W.repair(points, tris, "meshfix", (s) => steps.push(s));
  const rep = JSON.parse(r.report);
  const after = JSON.parse(W.check(r.points, r.tris));
  check("repair: closed, one body, no problem", rep.clean && after.open_edges === 0
    && after.non_manifold_edges === 0 && after.n_regions === 1, { rep, after });
  check("repair: the volume of the union (1000 + 1000 - 125)",
    Math.abs(after.signed_volume - 1875) < 0.01, after.signed_volume);
  check("repair: a progress call for each step", steps.length >= 12 && steps.includes("merge_bodies"), steps);
  const steps2 = [];
  const w = W.repair(points, tris, "alphawrap", (s) => steps2.push(s));
  const aw = JSON.parse(W.check(w.points, w.tris));
  check("repair: the alpha wrap gives a closed mesh", aw.open_edges === 0 && aw.non_manifold_edges === 0, aw);
}

console.log(`\n${problems.length} problems` + (problems.length ? ": " + problems.join(", ") : ""));
process.exit(problems.length ? 1 : 0);
