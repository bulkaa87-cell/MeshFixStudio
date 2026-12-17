// MeshFix Web: the check and the repair (Rust, WebAssembly) in a worker,
// so the page stays live during a long repair.
//
// Messages in:  { id, job: "check" | "repair", points, tris, method }
// Messages out: { id, progress: [step, count] } during a repair,
//               { id, result } or { id, error } at the end.

import init, { check, repair, version } from "./pkg/meshfix_wasm.js";

const ready = init();

self.onmessage = async (ev) => {
  const { id, job, points, tris, method } = ev.data;
  try {
    await ready;
    if (job === "version") {
      self.postMessage({ id, result: version() });
    } else if (job === "check") {
      self.postMessage({ id, result: JSON.parse(check(points, tris)) });
    } else if (job === "repair") {
      const r = repair(points, tris, method || "meshfix", (step, count) => {
        self.postMessage({ id, progress: [step, count] });
      });
      const out = { points: r.points, tris: r.tris, report: JSON.parse(r.report) };
      r.free();
      self.postMessage({ id, result: out }, [out.points.buffer, out.tris.buffer]);
    } else {
      throw new Error("unknown job " + job);
    }
  } catch (e) {
    // A panic of the Rust code stops the WebAssembly module: the page then
    // makes a new worker (see app.js).
    self.postMessage({ id, error: String(e && e.message ? e.message : e), fatal: e instanceof WebAssembly.RuntimeError });
  }
};
