//! Ambient occlusion of the vertices of a triangle mesh: for each vertex,
//! rays go into the half space over its normal (cosine-weighted), and a ray
//! that hits the mesh near the vertex makes the vertex darker. The result is
//! a factor per vertex (1 = open, 0 = closed) for the `shade` of
//! set_scalar_triangles.

use numpy::{IntoPyArray, PyArray1, PyReadonlyArray2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use rayon::prelude::*;

type V = [f32; 3];

const LEAF: usize = 4;

#[inline]
fn sub(a: V, b: V) -> V {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

#[inline]
fn dot(a: V, b: V) -> f32 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

#[inline]
fn cross(a: V, b: V) -> V {
    [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
}

#[inline]
fn unit(a: V) -> Option<V> {
    let l = dot(a, a).sqrt();
    (l > 1e-30 && l.is_finite()).then(|| [a[0] / l, a[1] / l, a[2] / l])
}

struct Node {
    lo: V,
    hi: V,
    // Leaf: first triangle in `tris`, count > 0. Inner: left child, count 0
    // (the right child is left + 1).
    first: u32,
    count: u32,
}

/// A bounding volume tree over the triangles, for "does the ray hit
/// anything before tmax".
struct Bvh {
    tris: Vec<[V; 3]>,
    nodes: Vec<Node>,
}

impl Bvh {
    fn new(mut tris: Vec<[V; 3]>) -> Self {
        let n = tris.len();
        let mut nodes = vec![Node { lo: [0.0; 3], hi: [0.0; 3], first: 0, count: 0 }];
        let mut stack = vec![(0usize, 0usize, n)];
        while let Some((ni, s, e)) = stack.pop() {
            let mut lo = [f32::MAX; 3];
            let mut hi = [f32::MIN; 3];
            let mut clo = [f32::MAX; 3];
            let mut chi = [f32::MIN; 3];
            for t in &tris[s..e] {
                for k in 0..3 {
                    for p in t {
                        lo[k] = lo[k].min(p[k]);
                        hi[k] = hi[k].max(p[k]);
                    }
                    let c = t[0][k] + t[1][k] + t[2][k];
                    clo[k] = clo[k].min(c);
                    chi[k] = chi[k].max(c);
                }
            }
            nodes[ni].lo = lo;
            nodes[ni].hi = hi;
            if e - s <= LEAF {
                nodes[ni].first = s as u32;
                nodes[ni].count = (e - s) as u32;
                continue;
            }
            let ax = (0..3)
                .max_by(|&a, &b| (chi[a] - clo[a]).total_cmp(&(chi[b] - clo[b])))
                .unwrap_or(0);
            let mid = (s + e) / 2;
            tris[s..e].select_nth_unstable_by(mid - s, |a, b| {
                let ca = a[0][ax] + a[1][ax] + a[2][ax];
                let cb = b[0][ax] + b[1][ax] + b[2][ax];
                ca.total_cmp(&cb)
            });
            let left = nodes.len();
            nodes.push(Node { lo: [0.0; 3], hi: [0.0; 3], first: 0, count: 0 });
            nodes.push(Node { lo: [0.0; 3], hi: [0.0; 3], first: 0, count: 0 });
            nodes[ni].first = left as u32;
            stack.push((left, s, mid));
            stack.push((left + 1, mid, e));
        }
        Self { tris, nodes }
    }

    /// The distance to the nearest hit of the ray o + t·d, 0 < t < tmax.
    fn hit(&self, o: V, d: V, tmax: f32) -> Option<f32> {
        if self.tris.is_empty() {
            return None;
        }
        let inv = [1.0 / d[0], 1.0 / d[1], 1.0 / d[2]];
        let mut best = tmax;
        let mut found = false;
        let mut stack = [0u32; 64];
        let mut sp = 1;
        while sp > 0 {
            sp -= 1;
            let nd = &self.nodes[stack[sp] as usize];
            // Slab test.
            let mut t0 = 0.0f32;
            let mut t1 = best;
            for k in 0..3 {
                let a = (nd.lo[k] - o[k]) * inv[k];
                let b = (nd.hi[k] - o[k]) * inv[k];
                let (a, b) = if a < b { (a, b) } else { (b, a) };
                t0 = t0.max(a);
                t1 = t1.min(b);
            }
            if t0 > t1 || t1.is_nan() {
                continue;
            }
            if nd.count > 0 {
                let f = nd.first as usize;
                for t in &self.tris[f..f + nd.count as usize] {
                    // Möller–Trumbore, both sides.
                    let e1 = sub(t[1], t[0]);
                    let e2 = sub(t[2], t[0]);
                    let pv = cross(d, e2);
                    let det = dot(e1, pv);
                    if det.abs() < 1e-20 {
                        continue;
                    }
                    let id = 1.0 / det;
                    let tv = sub(o, t[0]);
                    let u = dot(tv, pv) * id;
                    if !(0.0..=1.0).contains(&u) {
                        continue;
                    }
                    let qv = cross(tv, e1);
                    let v = dot(d, qv) * id;
                    if v < 0.0 || u + v > 1.0 {
                        continue;
                    }
                    let tt = dot(e2, qv) * id;
                    if tt >= 0.0 && tt < best {
                        best = tt;
                        found = true;
                    }
                }
            } else if sp + 2 <= stack.len() {
                stack[sp] = nd.first;
                stack[sp + 1] = nd.first + 1;
                sp += 2;
            }
        }
        found.then_some(best)
    }
}

/// Directions in the half space around +z, cosine-weighted (Hammersley
/// points: the same set for each vertex, turned by a random angle).
fn hemisphere(n: usize) -> Vec<(f32, f32, f32)> {
    (0..n)
        .map(|i| {
            let u = (i as f32 + 0.5) / n as f32;
            let v = (i as u32).reverse_bits() as f32 / 4_294_967_296.0;
            let r = u.sqrt();
            let phi = std::f32::consts::TAU * v;
            (r * phi.cos(), r * phi.sin(), (1.0 - u).max(0.0).sqrt())
        })
        .collect()
}

/// The occlusion of one vertex: 1 = nothing near, 0 = closed on all sides.
/// A hit at distance t counts (1 - t/reach): far things darken less.
fn occlusion_at(bvh: &Bvh, p: V, n: V, dirs: &[(f32, f32, f32)], reach: f32, eps: f32,
                turn: f32) -> f32 {
    let a = if n[0].abs() < 0.9 { [1.0, 0.0, 0.0] } else { [0.0, 1.0, 0.0] };
    let Some(t) = unit(cross(n, a)) else { return 1.0 };
    let b = cross(n, t);
    let (sn, cs) = turn.sin_cos();
    let o = [p[0] + n[0] * eps, p[1] + n[1] * eps, p[2] + n[2] * eps];
    let mut dark = 0.0;
    for &(x0, y0, z) in dirs {
        let x = x0 * cs - y0 * sn;
        let y = x0 * sn + y0 * cs;
        let d = [t[0] * x + b[0] * y + n[0] * z, t[1] * x + b[1] * y + n[1] * z,
                 t[2] * x + b[2] * y + n[2] * z];
        if let Some(h) = bvh.hit(o, d, reach) {
            dark += 1.0 - h / reach;
        }
    }
    1.0 - dark / dirs.len() as f32
}

/// Ambient occlusion per point: (N,) float32, 1 = open, 0 = closed.
/// points (N,3), tris (M,3), normals (N,3) (point normals, need not be unit
/// length). `reach`: hits farther than this do not count. A vertex whose
/// normal points into the body (flipped faces) gets the other side too: the
/// lighter of the two.
#[pyfunction]
#[pyo3(signature = (points, tris, normals, reach, rays=32))]
pub fn occlusion<'py>(py: Python<'py>, points: PyReadonlyArray2<'py, f32>,
                      tris: PyReadonlyArray2<'py, u32>, normals: PyReadonlyArray2<'py, f32>,
                      reach: f32, rays: usize) -> PyResult<Bound<'py, PyArray1<f32>>> {
    let p = points.as_array();
    let t = tris.as_array();
    let nr = normals.as_array();
    if p.ncols() != 3 || t.ncols() != 3 || nr.ncols() != 3 || nr.nrows() != p.nrows() {
        return Err(PyValueError::new_err("points (N,3), tris (M,3), normals (N,3)"));
    }
    if !(reach > 0.0 && reach.is_finite()) {
        return Err(PyValueError::new_err("reach > 0"));
    }
    let n = p.nrows();
    if t.iter().any(|&i| i as usize >= n) {
        return Err(PyValueError::new_err("triangle index out of range"));
    }
    let pts: Vec<V> = p.rows().into_iter().map(|r| [r[0], r[1], r[2]]).collect();
    let nrm: Vec<V> = nr.rows().into_iter().map(|r| [r[0], r[1], r[2]]).collect();
    let tri: Vec<[V; 3]> = t.rows().into_iter()
        .map(|r| [pts[r[0] as usize], pts[r[1] as usize], pts[r[2] as usize]]).collect();
    let rays = rays.clamp(4, 256);
    let out = py.detach(|| {
        let bvh = Bvh::new(tri);
        let dirs = hemisphere(rays);
        let eps = reach * 1e-4;
        (0..n).into_par_iter().map(|i| {
            let Some(nv) = unit(nrm[i]) else { return 1.0 };
            // A fixed random turn per vertex: no visible pattern, and the
            // same picture each time.
            let h = (i as u32).wrapping_mul(0x9E37_79B9) ^ 0x85EB_CA6B;
            let turn = (h >> 8) as f32 / 16_777_216.0 * std::f32::consts::TAU;
            let a = occlusion_at(&bvh, pts[i], nv, &dirs, reach, eps, turn);
            if a < 0.2 {
                let back = [-nv[0], -nv[1], -nv[2]];
                a.max(occlusion_at(&bvh, pts[i], back, &dirs, reach, eps, turn))
            } else {
                a
            }
        }).collect::<Vec<f32>>()
    });
    Ok(out.into_pyarray(py))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn quad(z: f32, s: f32) -> Vec<[V; 3]> {
        vec![[[-s, -s, z], [s, -s, z], [s, s, z]], [[-s, -s, z], [s, s, z], [-s, s, z]]]
    }

    #[test]
    fn open_and_covered() {
        let dirs = hemisphere(64);
        // Only the floor: a vertex on it sees the open sky.
        let floor = Bvh::new(quad(0.0, 10.0));
        let a = occlusion_at(&floor, [0.0, 0.0, 0.0], [0.0, 0.0, 1.0], &dirs, 5.0, 1e-4, 0.3);
        assert!((a - 1.0).abs() < 1e-6, "{a}");
        // A wide roof at height 1: nearly all rays hit it.
        let mut t = quad(0.0, 10.0);
        t.extend(quad(1.0, 100.0));
        let roofed = Bvh::new(t);
        let a = occlusion_at(&roofed, [0.0, 0.0, 0.0], [0.0, 0.0, 1.0], &dirs, 5.0, 1e-4, 0.3);
        assert!(a < 0.75, "{a}");
        // The roof out of reach: open again.
        let a = occlusion_at(&roofed, [0.0, 0.0, 0.0], [0.0, 0.0, 1.0], &dirs, 0.5, 1e-4, 0.3);
        assert!((a - 1.0).abs() < 1e-6, "{a}");
    }

    #[test]
    fn hit_distance() {
        let b = Bvh::new(quad(2.0, 1.0));
        let h = b.hit([0.1, 0.2, 0.0], [0.0, 0.0, 1.0], 10.0).unwrap();
        assert!((h - 2.0).abs() < 1e-5);
        assert!(b.hit([0.1, 0.2, 0.0], [0.0, 0.0, -1.0], 10.0).is_none());
        assert!(b.hit([5.0, 0.0, 0.0], [0.0, 0.0, 1.0], 10.0).is_none());
    }
}
