//! MeshFix Web: the repair and the check of the crate `meshfix` for the
//! browser. The web program (web/) calls these functions in a Web Worker.
//!
//! Points come as a flat Float64Array (x, y, z, x, y, z, …) in mm, the
//! triangles as a flat Uint32Array. The results are JSON texts, and the
//! repaired mesh comes back as flat arrays too.

use meshfix::{mesh_info, repair as do_repair, Mesh, MeshInfo, Method, RepairOptions};
use wasm_bindgen::prelude::*;

fn mesh_of(points: &[f64], tris: &[u32]) -> Result<(Vec<[f64; 3]>, Vec<[u32; 3]>), JsError> {
    if points.len() % 3 != 0 || tris.len() % 3 != 0 {
        return Err(JsError::new("points and triangles need groups of 3"));
    }
    let n = (points.len() / 3) as u32;
    if tris.iter().any(|&i| i >= n) {
        return Err(JsError::new("a triangle has a point index out of range"));
    }
    let p = points.chunks_exact(3).map(|c| [c[0], c[1], c[2]]).collect();
    let t = tris.chunks_exact(3).map(|c| [c[0], c[1], c[2]]).collect();
    Ok((p, t))
}

fn num(x: f64) -> String {
    if x.is_finite() { format!("{x}") } else { "null".into() }
}

fn info_json(i: &MeshInfo) -> String {
    format!(
        "{{\"vertices\":{},\"edges\":{},\"faces\":{},\"boundary_edges\":{},\"non_manifold_edges\":{},\"flipped_edges\":{},\"shells\":{}}}",
        i.vertices, i.edges, i.faces, i.boundary_edges, i.non_manifold_edges, i.flipped_edges, i.shells
    )
}

/// The geometry check (meshfix::check::check) as a JSON text: open_edges,
/// non_manifold_edges, bad_winding, n_regions, area, degenerate,
/// signed_volume, part_volumes, hole_sizes (largest first), and "info"
/// (the counts of the repair report).
#[wasm_bindgen]
pub fn check(points: &[f64], tris: &[u32]) -> Result<String, JsError> {
    let (p, t) = mesh_of(points, tris)?;
    let r = meshfix::check::check(&p, &t, 400);
    let info = mesh_info(&Mesh::new(p, t));
    let vols: Vec<String> = r.part_volumes.iter().map(|&v| num(v)).collect();
    let holes: Vec<String> = r.hole_sizes.iter().map(|&v| num(v)).collect();
    Ok(format!(
        "{{\"open_edges\":{},\"non_manifold_edges\":{},\"bad_winding\":{},\"n_regions\":{},\"area\":{},\"degenerate\":{},\"signed_volume\":{},\"part_volumes\":[{}],\"hole_sizes\":[{}],\"info\":{}}}",
        r.open_edges, r.non_manifold_edges, r.bad_winding, r.n_regions, num(r.area), r.degenerate,
        num(r.signed_volume), vols.join(","), holes.join(","), info_json(&info)
    ))
}

/// The result of repair(): the mesh and the report.
#[wasm_bindgen]
pub struct Repaired {
    points: Vec<f64>,
    tris: Vec<u32>,
    report: String,
}

#[wasm_bindgen]
impl Repaired {
    #[wasm_bindgen(getter)]
    pub fn points(&self) -> Vec<f64> {
        self.points.clone()
    }
    #[wasm_bindgen(getter)]
    pub fn tris(&self) -> Vec<u32> {
        self.tris.clone()
    }
    #[wasm_bindgen(getter)]
    pub fn report(&self) -> String {
        self.report.clone()
    }
}

/// The repair of meshfix (the 12 steps and the fallbacks, as in MeshFix
/// Studio). method: "meshfix", "alphawrap" or "volume". progress(step id,
/// count) is called after each step. The points are in mm.
#[wasm_bindgen]
pub fn repair(points: &[f64], tris: &[u32], method: &str, progress: &js_sys::Function) -> Result<Repaired, JsError> {
    let method = Method::from_name(method).ok_or_else(|| JsError::new(&format!("no method {method}")))?;
    let (p, t) = mesh_of(points, tris)?;
    if t.is_empty() {
        return Err(JsError::new("the mesh has no triangles"));
    }
    let opts = RepairOptions { method, ..Default::default() };
    let mut m = Mesh::new(p, t);
    let report = do_repair(&mut m, &opts, |stage, count| {
        let _ = progress.call2(&JsValue::NULL, &JsValue::from_str(stage.name()), &JsValue::from_f64(count as f64));
    })
    .map_err(|e| JsError::new(&e.to_string()))?;
    let steps: Vec<String> = report
        .stages
        .iter()
        .map(|s| format!("[\"{}\",{},{}]", s.stage.name(), s.count, num(s.time.as_secs_f64())))
        .collect();
    let undone: Vec<String> = report.undone.iter().map(|s| format!("\"{}\"", s.name())).collect();
    let fallback = report.fallback.map(|s| format!("\"{}\"", s.name())).unwrap_or_else(|| "null".into());
    let json = format!(
        "{{\"before\":{},\"after\":{},\"stages\":[{}],\"undone\":[{}],\"fallback\":{},\"method\":\"{}\",\"clean\":{}}}",
        info_json(&report.before), info_json(&report.after), steps.join(","), undone.join(","),
        fallback, method.name(), meshfix::is_clean(&m)
    );
    Ok(Repaired {
        points: m.vertices.iter().flat_map(|v| v.iter().copied()).collect(),
        tris: m.triangles.iter().flat_map(|t| t.iter().copied()).collect(),
        report: json,
    })
}

/// The version of the crate (the same as MeshFix Studio).
#[wasm_bindgen]
pub fn version() -> String {
    env!("CARGO_PKG_VERSION").into()
}
