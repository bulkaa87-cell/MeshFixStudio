// MeshFix Web: the page. Open → check → repair → save, on a phone.
// The repair is the Rust code of MeshFix Studio (crate meshfix) as
// WebAssembly, in a worker (worker.js).

import { View, COLORS } from "./view.js";
import * as F from "./formats.js";
import { tr, num, setLanguage, language, translatePage } from "./i18n.js";

const STEP_NAMES = {
  stitch_seams: "Stitch seams", fill_tiny_holes: "Fill tiny holes", remove_duplicates: "Remove duplicates",
  fix_orientation: "Fix orientation", fill_tiny_holes_again: "Fill tiny holes (2)", stitch_seams_again: "Stitch seams (2)",
  fix_orientation_again: "Fix orientation (2)", fill_holes: "Fill holes", merge_bodies: "Merge bodies",
  fix_degenerate_faces: "Fix degenerate faces", remove_tiny_shells: "Remove tiny shells",
  split_t_junctions: "Split T-junctions", alpha_wrap: "Alpha wrap", volume_rebuild: "Volume rebuild",
  stl_safe_output: "STL-safe output",
};
const N_STEPS = 13;
const UNIT_NAMES = { 0.001: "mm", 0.01: "cm", 1: "m", 0.0254: "in", 1e-6: "µm", 1000: "km", 0.3048: "ft" };

const $ = (id) => document.getElementById(id);
const state = { model: null, before: null, repaired: false, edges: [], busy: false };

// ---------------------------------------------------------------- worker
let worker = null;
let jobId = 0;
const pending = new Map();

function startWorker() {
  worker = new Worker(new URL("./worker.js", import.meta.url), { type: "module" });
  worker.onmessage = (ev) => {
    const { id, result, error, progress, fatal } = ev.data;
    const p = pending.get(id);
    if (!p) return;
    if (progress) { p.onProgress?.(...progress); return; }
    pending.delete(id);
    if (fatal) { worker.terminate(); startWorker(); }
    if (error !== undefined) p.reject(new Error(error));
    else p.resolve(result);
  };
  worker.onerror = (ev) => {
    for (const p of pending.values()) p.reject(new Error(ev.message || "the worker stopped"));
    pending.clear();
  };
}

function run(job, data = {}, onProgress = null, transfer = []) {
  return new Promise((resolve, reject) => {
    const id = ++jobId;
    pending.set(id, { resolve, reject, onProgress });
    worker.postMessage({ id, job, ...data }, transfer);
  });
}

// ------------------------------------------------------------------- UI
let view;

function log(text) {
  const t = new Date().toLocaleTimeString(language() === "uk" ? "uk-UA" : "en-GB");
  $("log").textContent += `${t}  ${text}\n`;
  $("log").scrollTop = $("log").scrollHeight;
}

function busy(text, fraction = null) {
  state.busy = text !== null;
  $("busy").hidden = !state.busy;
  if (state.busy) {
    $("busy-text").textContent = text;
    const bar = $("busy-bar");
    if (fraction === null) bar.removeAttribute("value");
    else bar.value = fraction;
  }
  sync();
}

function toast(text, action = null, label = "") {
  const el = $("toast");
  el.innerHTML = "";
  const span = document.createElement("span");
  span.textContent = text;
  el.append(span);
  if (action) {
    const b = document.createElement("button");
    b.textContent = label;
    b.className = "primary";
    b.onclick = () => { el.hidden = true; action(); };
    el.append(b);
  }
  el.hidden = false;
  if (!action) setTimeout(() => { el.hidden = true; }, 3500);
}

function sync() {
  const has = !!state.model;
  $("btn-repair").disabled = !has || state.busy;
  $("btn-undo").disabled = !state.before || state.busy;
  $("btn-save").disabled = !has || state.busy;
  $("btn-share").disabled = !has || state.busy;
  $("units").disabled = !has || state.busy;
  $("empty").hidden = has;
  $("layers").hidden = !has;
}

function colorOf(i, n) {
  return n <= 1 ? COLORS.body : COLORS.bodies[i % COLORS.bodies.length];
}

function showModel(fit) {
  const bodies = state.model.bodies;
  state.edges = bodies.map((b) => (b.visible === false ? {} : F.problemEdges(b)));
  view.setModel(bodies.map((b, i) => ({ ...b, color: colorOf(i, bodies.length) })), state.edges, fit);
  const ul = $("bodies");
  ul.innerHTML = "";
  bodies.forEach((b, i) => {
    const li = document.createElement("li");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = b.visible !== false;
    box.onchange = () => { b.visible = box.checked; showModel(false); check(); };
    const sw = document.createElement("span");
    sw.className = "sw";
    sw.style.background = colorOf(i, bodies.length);
    const nm = document.createElement("span");
    nm.className = "nm";
    nm.textContent = b.name;
    const cnt = document.createElement("span");
    cnt.className = "cnt";
    cnt.textContent = num(b.tris.length / 3);
    li.append(box, sw, nm, cnt);
    ul.append(li);
  });
  $("n-bodies").textContent = num(bodies.length);
}

function visibleBodies() {
  return state.model.bodies.filter((b) => b.visible !== false);
}

// One mesh of the visible bodies, for the check.
function merged(bodies) {
  const np = bodies.reduce((s, b) => s + b.points.length, 0);
  const nt = bodies.reduce((s, b) => s + b.tris.length, 0);
  const points = new Float64Array(np);
  const tris = new Uint32Array(nt);
  let op = 0, ot = 0;
  for (const b of bodies) {
    points.set(b.points, op);
    const base = op / 3;
    for (let i = 0; i < b.tris.length; i++) tris[ot + i] = b.tris[i] + base;
    op += b.points.length;
    ot += b.tris.length;
  }
  return { points, tris };
}

async function check() {
  const bodies = visibleBodies();
  if (!bodies.length) { $("stats").innerHTML = ""; $("status").textContent = ""; return; }
  const { points, tris } = merged(bodies);
  const nTris = tris.length / 3;
  const d = await run("check", { points, tris }, null, [points.buffer, tris.buffer]);
  const unit = state.model.unit;
  let lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const b of bodies) {
    for (let i = 0; i < b.points.length; i += 3) {
      for (let k = 0; k < 3; k++) {
        lo[k] = Math.min(lo[k], b.points[i + k]);
        hi[k] = Math.max(hi[k], b.points[i + k]);
      }
    }
  }
  const mm = unit * 1000;
  const size = [0, 1, 2].map((k) => num((hi[k] - lo[k]) * mm, 1)).join(" × ") + " mm";
  const vol = num(Math.abs(d.signed_volume) * mm * mm * mm / 1000, 2) + " cm³";
  const flipped = state.edges.reduce((s, e) => s + (e.flip ? e.flip.length / 6 : 0), 0);
  const closed = d.open_edges === 0 && d.non_manifold_edges === 0;
  // A closed part with a negative volume is inside out (MeshFix Studio:
  // «flipped part»).
  const inverted = d.part_volumes.filter((v) => v < 0).length;
  const rows = [
    ["Triangles", num(nTris), false],
    ["Open edges", num(d.open_edges), d.open_edges > 0],
    ["Non-manifold edges", num(d.non_manifold_edges), d.non_manifold_edges > 0],
    ["Flipped edges", num(flipped), flipped > 0],
    ["Degenerate faces", num(d.degenerate), d.degenerate > 0],
    ["Holes", num(d.hole_sizes.length), d.hole_sizes.length > 0],
    ["Separate parts", num(d.n_regions), false],
    ["Inside-out parts", num(inverted), inverted > 0],
    ["Closed", tr(closed ? "yes" : "no"), !closed],
    ["Size", size, false],
    ["Volume", vol, false],
  ];
  $("stats").innerHTML = "";
  for (const [k, v, bad] of rows) {
    const tr_ = document.createElement("tr");
    if (bad) tr_.className = "bad";
    const a = document.createElement("td");
    a.textContent = tr(k);
    const b = document.createElement("td");
    b.textContent = v;
    tr_.append(a, b);
    $("stats").append(tr_);
  }
  const clean = closed && flipped === 0 && inverted === 0 && d.degenerate === 0;
  $("status").textContent = tr(clean ? "The mesh is clean." : "The mesh has problems.");
  $("status").className = "status " + (clean ? "good" : "bad");
  $("n-open").textContent = num(d.open_edges);
  $("n-nm").textContent = num(d.non_manifold_edges);
  $("n-flip").textContent = num(flipped);
}

// ------------------------------------------------------------------ open
async function openFiles(files) {
  if (state.busy || !files.length) return;
  const name = files.length === 1 ? files[0].name : tr("{n} files", { n: files.length });
  try {
    busy(tr("Reading {name}…", { name }));
    const list = [];
    for (const f of files) list.push({ name: f.name, buffer: await f.arrayBuffer() });
    const r = await F.openFiles(list, (what) => busy(tr("Reading {name}…", { name: what })));
    const guess = F.guessUnit(r.bodies, r.unit);
    state.model = { name: files.length === 1 ? F.stemOf(files[0].name) : "model", bodies: r.bodies, unit: guess.unit };
    state.before = null;
    state.repaired = false;
    selectUnit(guess.unit);
    showModel(true);
    const n = r.bodies.reduce((s, b) => s + b.tris.length / 3, 0);
    log(tr("Opened {name}: {n} triangles", { name, n: num(n) }));
    if (guess.why === "file") log(tr("The file gives the unit: {unit}", { unit: UNIT_NAMES[guess.unit] || guess.unit + " m" }));
    else log(tr("Units guessed from the size {span}: {unit}", { span: num(guess.span, 3), unit: UNIT_NAMES[guess.unit] }));
    if (files.some((f) => F.ARCHIVE_SUFFIXES.includes(F.suffixOf(f.name)))) {
      log(tr("ZIP: {n} mesh files opened", { n: r.opened }));
      if (r.skipped.length) log(tr("ZIP: {n} other files skipped: {names}", { n: r.skipped.length, names: r.skipped.slice(0, 8).join(", ") + (r.skipped.length > 8 ? " …" : "") }));
      for (const f of r.failed) log(tr("ZIP: not read: {file}", { file: f }));
    }
    busy(tr("Checking…"));
    await check();
  } catch (e) {
    log(tr("Failed: {message}", { message: e.message }));
    toast(tr("Failed: {message}", { message: e.message }));
  } finally {
    busy(null);
  }
}

function selectUnit(u) {
  const sel = $("units");
  let best = null;
  for (const o of sel.options) if (Math.abs(+o.value - u) < 1e-12) best = o;
  if (!best) {
    best = new Option(UNIT_NAMES[u] || `${u} m`, String(u));
    sel.add(best);
  }
  sel.value = best.value;
}

// ---------------------------------------------------------------- repair
async function repair() {
  if (state.busy || !state.model) return;
  const method = $("method").value;
  const bodies = state.model.bodies;
  const k = state.model.unit * 1000; // file units → mm
  const out = [];
  const t0 = performance.now();
  let before = 0, after = 0;
  try {
    for (const [i, b] of bodies.entries()) {
      before += b.tris.length / 3;
      if (b.visible === false) { out.push(b); after += b.tris.length / 3; continue; }
      let step = 0;
      const label = bodies.length > 1 ? `${b.name} (${i + 1}/${bodies.length})` : b.name;
      busy(tr("Repairing {name}: {step}", { name: label, step: tr("Starting…") }), i / bodies.length);
      const points = b.points.map((x) => x * k);
      const tris = b.tris.slice();
      const r = await run("repair", { points, tris, method }, (id) => {
        step++;
        busy(tr("Repairing {name}: {step}", { name: label, step: tr(STEP_NAMES[id] || id) }),
          (i + Math.min(step, N_STEPS) / N_STEPS) / bodies.length);
      }, [points.buffer, tris.buffer]);
      const pts = r.points;
      for (let j = 0; j < pts.length; j++) pts[j] /= k;
      out.push({ name: b.name, points: pts, tris: r.tris, visible: b.visible });
      after += r.tris.length / 3;
      if (r.report.fallback) log(tr("The repair used the fallback: {name}", { name: tr(STEP_NAMES[r.report.fallback] || r.report.fallback) }));
    }
    state.before = state.model.bodies;
    state.model = { ...state.model, bodies: out };
    state.repaired = true;
    showModel(false);
    log(tr("Repaired in {s} s: {before} → {after} triangles", { s: num((performance.now() - t0) / 1000, 1), before: num(before), after: num(after) }));
    busy(tr("Checking…"));
    await check();
  } catch (e) {
    log(tr("Failed: {message}", { message: e.message }));
    toast(tr("The repair stopped with an error. The model is as before."));
  } finally {
    busy(null);
  }
}

async function undo() {
  if (!state.before || state.busy) return;
  state.model = { ...state.model, bodies: state.before };
  state.before = null;
  state.repaired = false;
  showModel(false);
  log(tr("Undo: the model before the repair"));
  await check();
  sync();
}

// ------------------------------------------------------------------ save
async function fileOut() {
  const key = $("format").value;
  const fmt = F.EXPORTS[key];
  localStorage.setItem("format", key);
  const bytes = await F.writeModel(visibleBodies(), key, state.model.unit * 1000);
  const name = state.model.name + (state.repaired ? "_repaired" : "") + fmt.suffix;
  return new File([bytes], name, { type: fmt.mime });
}

async function save() {
  if (!state.model || state.busy) return;
  const file = await fileOut();
  const url = URL.createObjectURL(file);
  const a = document.createElement("a");
  a.href = url;
  a.download = file.name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
  log(tr("Saved {name}", { name: file.name }));
}

async function share() {
  if (!state.model || state.busy) return;
  const file = await fileOut();
  try {
    await navigator.share({ files: [file], title: file.name });
  } catch (e) {
    if (e.name !== "AbortError") log(tr("Failed: {message}", { message: e.message }));
  }
}

// ------------------------------------------------------------ the start
function fillFormats() {
  const sel = $("format");
  sel.innerHTML = "";
  for (const [key, f] of Object.entries(F.EXPORTS)) sel.add(new Option(f.label, key));
  sel.value = localStorage.getItem("format") || "stl";
}

function applyLanguage() {
  translatePage();
  $("btn-lang").textContent = language() === "uk" ? "UK" : "EN";
  if (state.model) check();
}

async function sharedFiles() {
  // Files that another app shared to this program (sw.js keeps them).
  if (!new URLSearchParams(location.search).has("shared") || !("caches" in self)) return [];
  const cache = await caches.open("meshfix-shared");
  const files = [];
  for (const req of await cache.keys()) {
    const res = await cache.match(req);
    const name = decodeURIComponent(res.headers.get("x-name") || "shared.stl");
    files.push(new File([await res.blob()], name));
    await cache.delete(req);
  }
  history.replaceState(null, "", location.pathname);
  return files;
}

async function main() {
  setLanguage(language());
  applyLanguage();
  fillFormats();
  try {
    view = new View($("canvas"));
  } catch (e) {
    $("empty").textContent = e.message;
    return;
  }
  startWorker();
  run("version").then((v) => { $("version").textContent = "v" + v; }).catch(() => {});

  $("file").addEventListener("change", (e) => { openFiles([...e.target.files]); e.target.value = ""; });
  $("btn-repair").onclick = repair;
  $("btn-undo").onclick = undo;
  $("btn-save").onclick = save;
  $("btn-share").onclick = share;
  $("btn-lang").onclick = () => { setLanguage(language() === "uk" ? "en" : "uk"); applyLanguage(); };
  $("units").onchange = () => {
    if (!state.model) return;
    state.model.unit = +$("units").value;
    check();
  };
  for (const box of document.querySelectorAll("[data-layer]")) {
    box.onchange = () => { view.show[box.dataset.layer] = box.checked; view.redraw(); };
  }
  if (navigator.canShare && navigator.canShare({ files: [new File(["x"], "x.stl", { type: "model/stl" })] })) {
    $("btn-share").hidden = false;
  }

  // Drop files on the page (a computer or a tablet).
  addEventListener("dragover", (e) => { e.preventDefault(); document.body.classList.add("dragging"); });
  addEventListener("dragleave", () => document.body.classList.remove("dragging"));
  addEventListener("drop", (e) => {
    e.preventDefault();
    document.body.classList.remove("dragging");
    openFiles([...e.dataTransfer.files]);
  });

  // An installed program: «Open with» (file_handlers in the manifest).
  if ("launchQueue" in self) {
    launchQueue.setConsumer(async (params) => {
      const files = await Promise.all((params.files || []).map((h) => h.getFile()));
      if (files.length) openFiles(files);
    });
  }

  // Install button (Android Chrome).
  let prompt = null;
  addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); prompt = e; $("btn-install").hidden = false; });
  $("btn-install").onclick = async () => { if (prompt) { prompt.prompt(); prompt = null; $("btn-install").hidden = true; } };

  if ("serviceWorker" in navigator && location.protocol !== "file:") {
    const reg = await navigator.serviceWorker.register("sw.js").catch(() => null);
    if (reg) {
      reg.addEventListener("updatefound", () => {
        const nw = reg.installing;
        nw?.addEventListener("statechange", () => {
          if (nw.state === "installed" && navigator.serviceWorker.controller) {
            toast(tr("A new version is ready. Reload?"), () => {
              navigator.serviceWorker.addEventListener("controllerchange", () => location.reload());
              nw.postMessage("skip-waiting");
            }, tr("Reload"));
          }
        });
      });
    }
  }

  const shared = await sharedFiles();
  if (shared.length) openFiles(shared);
  sync();
}

main();

// For the tests (tests/test_web.mjs drives the page in a browser).
window.meshfix = { state, openFiles, repair, undo, fileOut, check };
