//! The screen-space shade (`Renderer.set_effects`): ambient occlusion and
//! cavity for each pixel, from the normals and the depth of the layers that
//! have effects. fx.wgsl does it on the GPU; this module does the same
//! steps with the same constants for the CPU renderer (cpu.rs). It also
//! makes the projection that both renderers need.
//!
//! The shade does not depend on the triangles of the mesh. A per-vertex
//! shade (the `shade` of set_scalar_triangles) spreads each value over
//! the triangles of the vertex: on the long, thin triangles of a CAD mesh
//! that looks torn, and a finer mesh costs millions of triangles.

use rayon::prelude::*;

/// Row-major 4 × 4.
pub(crate) type M64 = [[f64; 4]; 4];

// Keep equal to fx.wgsl.
const AO_SAMPLES: usize = 16;
const AO_BIAS: f32 = 0.03;
const AO_NEAR: f32 = 0.15;
const CAV_DEAD: f32 = 0.12;
const CAV_GAIN: f32 = 2.0;
const CAV_PLANE: f32 = 3.0;
const BLUR_PLANE: f32 = 1.5;
// Keep equal to fx_factor in shaders.wgsl.
const AO_MIN: f32 = 0.2;
const CAV_DARK: f32 = 0.45;
const CAV_LIGHT: f32 = 0.15;

fn rows64(m: &[f32]) -> Option<M64> {
    if m.len() != 16 {
        return None;
    }
    let mut o = [[0.0f64; 4]; 4];
    for r in 0..4 {
        for c in 0..4 {
            o[r][c] = m[r * 4 + c] as f64;
        }
    }
    Some(o)
}

fn mul64(a: &M64, b: &M64) -> M64 {
    let mut o = [[0.0f64; 4]; 4];
    for r in 0..4 {
        for c in 0..4 {
            o[r][c] = (0..4).map(|k| a[r][k] * b[k][c]).sum();
        }
    }
    o
}

/// The inverse (Gauss-Jordan with the largest pivot), or None.
pub(crate) fn invert(m: &M64) -> Option<M64> {
    let mut a = *m;
    let mut inv = [[0.0f64; 4]; 4];
    for (i, row) in inv.iter_mut().enumerate() {
        row[i] = 1.0;
    }
    for c in 0..4 {
        let p = (c..4).max_by(|&x, &y| a[x][c].abs().total_cmp(&a[y][c].abs()))?;
        if !(a[p][c].abs() > 1e-300) || !a[p][c].is_finite() {
            return None;
        }
        a.swap(c, p);
        inv.swap(c, p);
        let k = 1.0 / a[c][c];
        for j in 0..4 {
            a[c][j] *= k;
            inv[c][j] *= k;
        }
        for r in 0..4 {
            if r != c {
                let f = a[r][c];
                if f != 0.0 {
                    for j in 0..4 {
                        a[r][j] -= f * a[c][j];
                        inv[r][j] -= f * inv[c][j];
                    }
                }
            }
        }
    }
    inv.iter().flatten().all(|x| x.is_finite()).then_some(inv)
}

/// The projection (view space -> clip space) and its inverse, row-major:
/// P = view_proj · view⁻¹. The arguments are the row-major matrices that
/// Python gives to `render` / `screenshot`. None: a matrix is singular.
pub(crate) fn projection(view_proj: &[f32], view: &[f32]) -> Option<(M64, M64)> {
    let vp = rows64(view_proj)?;
    let v = rows64(view)?;
    let p = mul64(&vp, &invert(&v)?);
    let ip = invert(&p)?;
    Some((p, ip))
}

/// Column-major f32 (the layout of a mat4x4 in WGSL).
pub(crate) fn cols(m: &M64) -> [[f32; 4]; 4] {
    let mut o = [[0.0f32; 4]; 4];
    for r in 0..4 {
        for c in 0..4 {
            o[c][r] = m[r][c] as f32;
        }
    }
    o
}

/// The factor of the colour of a pixel of a layer with effects: `t` =
/// (occlusion, cavity) of `shade`, `amount` = (ambient occlusion, cavity)
/// of set_effects. The same as fx_factor in shaders.wgsl.
pub(crate) fn factor(t: [f32; 2], amount: [f32; 2]) -> f32 {
    let ao = t[0].clamp(0.0, 1.0);
    let k_ao = 1.0 + amount[0] * (AO_MIN + (1.0 - AO_MIN) * ao * ao - 1.0);
    let c = t[1].clamp(-1.0, 1.0);
    let k_cav = 1.0 + amount[1] * if c > 0.0 { CAV_LIGHT * c } else { CAV_DARK * c };
    k_ao * k_cav
}

/// The geometry pass: one sample per pixel, row by row from the top.
/// `depth` 0..1 (1 = nothing there), `norm` the view-space normal turned to
/// the camera, `on` = a layer with effects is there.
pub(crate) struct GBuf {
    pub w: usize,
    pub h: usize,
    pub depth: Vec<f32>,
    pub norm: Vec<[f32; 3]>,
    pub on: Vec<bool>,
}

/// set_effects: the amounts (0 = off), the reach of the occlusion in world
/// units, and the device pixels per logical pixel.
#[derive(Clone, Copy)]
pub(crate) struct Fx {
    pub ao: f32,
    pub cavity: f32,
    pub reach: f32,
    pub scale: f32,
}

type M4 = [[f32; 4]; 4];

fn mul4(m: &M4, v: [f32; 4]) -> [f32; 4] {
    let mut o = [0.0f32; 4];
    for (r, x) in o.iter_mut().enumerate() {
        *x = m[r][0] * v[0] + m[r][1] * v[1] + m[r][2] * v[2] + m[r][3] * v[3];
    }
    o
}

fn f32m(m: &M64) -> M4 {
    let mut o = [[0.0f32; 4]; 4];
    for r in 0..4 {
        for c in 0..4 {
            o[r][c] = m[r][c] as f32;
        }
    }
    o
}

fn sub(a: [f32; 3], b: [f32; 3]) -> [f32; 3] {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

fn dot(a: [f32; 3], b: [f32; 3]) -> f32 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

fn cross(a: [f32; 3], b: [f32; 3]) -> [f32; 3] {
    [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
}

fn unit(a: [f32; 3]) -> [f32; 3] {
    let l = dot(a, a).sqrt();
    if l > 0.0 { [a[0] / l, a[1] / l, a[2] / l] } else { a }
}

fn bayer(x: i64, y: i64) -> f32 {
    const M: [f32; 16] = [0.0, 8.0, 2.0, 10.0, 12.0, 4.0, 14.0, 6.0,
                          3.0, 11.0, 1.0, 9.0, 15.0, 7.0, 13.0, 5.0];
    (M[((y & 3) * 4 + (x & 3)) as usize] + 0.5) / 16.0
}

fn smoothstep(e0: f32, e1: f32, x: f32) -> f32 {
    let t = ((x - e0) / (e1 - e0)).clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

/// The steps of fx.wgsl on one G-buffer.
struct Pass<'a> {
    gb: &'a GBuf,
    p: M4,
    ip: M4,
    fx: Fx,
}

impl Pass<'_> {
    fn inside(&self, x: i64, y: i64) -> bool {
        x >= 0 && y >= 0 && (x as usize) < self.gb.w && (y as usize) < self.gb.h
    }

    fn at(&self, x: i64, y: i64) -> usize {
        y as usize * self.gb.w + x as usize
    }

    /// The view-space point of pixel (x, y) at the depth d.
    fn view_at(&self, x: i64, y: i64, d: f32) -> [f32; 3] {
        let u = (x as f32 + 0.5) / self.gb.w as f32;
        let v = (y as f32 + 0.5) / self.gb.h as f32;
        let c = mul4(&self.ip, [u * 2.0 - 1.0, 1.0 - v * 2.0, d, 1.0]);
        [c[0] / c[3], c[1] / c[3], c[2] / c[3]]
    }

    fn pixel_size(&self, v: [f32; 3]) -> f32 {
        let c = mul4(&self.p, [v[0], v[1], v[2], 1.0]);
        2.0 * c[3].abs() / (self.p[1][1].abs().max(1e-20) * self.gb.h as f32)
    }

    fn occlusion(&self, x: i64, y: i64, v: [f32; 3], n: [f32; 3]) -> f32 {
        let reach = self.fx.reach;
        let a = if n[0].abs() > 0.9 { [0.0, 1.0, 0.0] } else { [1.0, 0.0, 0.0] };
        let t = unit(cross(n, a));
        let b = cross(n, t);
        let turn = bayer(x, y) * std::f32::consts::TAU;
        let shift = bayer(y + 1, x + 2);
        let (w, h) = (self.gb.w as f32, self.gb.h as f32);
        let mut hidden = 0.0f32;
        for i in 0..AO_SAMPLES {
            let u = (i as f32 + 0.5) / AO_SAMPLES as f32;
            let phi = i as f32 * 2.399_963_2 + turn;
            let r = u.sqrt();
            let (sn, cs) = phi.sin_cos();
            let z = (1.0 - u).max(0.0).sqrt();
            let dir = [t[0] * r * cs + b[0] * r * sn + n[0] * z,
                       t[1] * r * cs + b[1] * r * sn + n[1] * z,
                       t[2] * r * cs + b[2] * r * sn + n[2] * z];
            let f = (i as f32 * 0.618_034 + shift).fract();
            let s = reach * (AO_NEAR + (1.0 - AO_NEAR) * f * f);
            let q = [v[0] + dir[0] * s, v[1] + dir[1] * s, v[2] + dir[2] * s];
            let c = mul4(&self.p, [q[0], q[1], q[2], 1.0]);
            if c[3] <= 1e-20 {
                continue;
            }
            let ku = (c[0] / c[3] * 0.5 + 0.5) * w;
            let kv = (0.5 - c[1] / c[3] * 0.5) * h;
            let (kx, ky) = (ku.floor() as i64, kv.floor() as i64);
            if !self.inside(kx, ky) {
                continue;
            }
            let d = self.gb.depth[self.at(kx, ky)];
            if d >= 1.0 {
                continue;
            }
            let wv = self.view_at(kx, ky, d);
            let range = smoothstep(0.0, 1.0, reach / (v[2] - wv[2]).abs().max(1e-20));
            if wv[2] >= q[2] + AO_BIAS * reach {
                hidden += range;
            }
        }
        1.0 - hidden / AO_SAMPLES as f32
    }

    fn side(&self, x: i64, y: i64, v: [f32; 3], n: [f32; 3], tol: f32) -> [f32; 3] {
        if !self.inside(x, y) {
            return n;
        }
        let i = self.at(x, y);
        if !self.gb.on[i] {
            return n;
        }
        let w = self.view_at(x, y, self.gb.depth[i]);
        if dot(sub(w, v), n).abs() > tol {
            return n;
        }
        self.gb.norm[i]
    }

    fn cavity(&self, x: i64, y: i64, v: [f32; 3], n: [f32; 3]) -> f32 {
        let o = (self.fx.scale.round() as i64).max(1);
        let tol = CAV_PLANE * o as f32 * self.pixel_size(v);
        let nl = self.side(x - o, y, v, n, tol);
        let nr = self.side(x + o, y, v, n, tol);
        let nu = self.side(x, y - o, v, n, tol);
        let nd = self.side(x, y + o, v, n, tol);
        let c = (nr[0] - nl[0]) + (nu[1] - nd[1]);
        let m = ((c.abs() - CAV_DEAD) * CAV_GAIN).clamp(0.0, 1.0);
        if c > 0.0 { m } else if c < 0.0 { -m } else { 0.0 }
    }

    /// fs_effects: (occlusion, cavity) of one pixel.
    fn raw(&self, x: i64, y: i64) -> [f32; 2] {
        let i = self.at(x, y);
        if !self.gb.on[i] {
            return [1.0, 0.0];
        }
        let n = self.gb.norm[i];
        let v = self.view_at(x, y, self.gb.depth[i]);
        let ao = if self.fx.ao > 0.0 && self.fx.reach > 0.0 { self.occlusion(x, y, v, n) }
                 else { 1.0 };
        let cav = if self.fx.cavity > 0.0 { self.cavity(x, y, v, n) } else { 0.0 };
        [ao, cav]
    }

    /// fs_blur: the mean over the same surface (occlusion 4 × 4, cavity
    /// 3 × 3 with the weights 1 2 1).
    fn blur(&self, raw: &[[f32; 2]], x: i64, y: i64) -> [f32; 2] {
        let i = self.at(x, y);
        if !self.gb.on[i] {
            return [1.0, 0.0];
        }
        let n = self.gb.norm[i];
        let v = self.view_at(x, y, self.gb.depth[i]);
        let px = self.pixel_size(v);
        let (mut ao, mut aw, mut cv, mut cw) = (0.0f32, 0.0f32, 0.0f32, 0.0f32);
        for dy in -2i64..=2 {
            for dx in -2i64..=2 {
                let (kx, ky) = (x + dx, y + dy);
                if !self.inside(kx, ky) {
                    continue;
                }
                let k = self.at(kx, ky);
                if !self.gb.on[k] {
                    continue;
                }
                let w = self.view_at(kx, ky, self.gb.depth[k]);
                let steps = 1.0 + (dx.abs() + dy.abs()) as f32;
                let far = dot(sub(w, v), n).abs() > BLUR_PLANE * px * steps;
                if dx < 2 && dy < 2 && !far {
                    ao += raw[k][0];
                    aw += 1.0;
                }
                if dx.abs() <= 1 && dy.abs() <= 1 && (w[2] - v[2]).abs() <= 8.0 * px * steps {
                    let wt = ((2 - dx.abs()) * (2 - dy.abs())) as f32;
                    cv += raw[k][1] * wt;
                    cw += wt;
                }
            }
        }
        [if aw > 0.0 { ao / aw } else { 1.0 }, if cw > 0.0 { cv / cw } else { 0.0 }]
    }
}

/// (occlusion, cavity) of each pixel of the G-buffer after the blur:
/// occlusion 0..1 (1 = open), cavity -1..1 (> 0 convex). (1, 0) where no
/// layer with effects is. `p`, `ip`: `projection`.
pub(crate) fn shade(gb: &GBuf, p: &M64, ip: &M64, fx: Fx) -> Vec<[f32; 2]> {
    let pass = Pass { gb, p: f32m(p), ip: f32m(ip), fx };
    let (w, h) = (gb.w, gb.h);
    let raw: Vec<[f32; 2]> = (0..w * h).into_par_iter()
        .map(|i| pass.raw((i % w) as i64, (i / w) as i64)).collect();
    (0..w * h).into_par_iter()
        .map(|i| pass.blur(&raw, (i % w) as i64, (i / w) as i64)).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn eye() -> Vec<f32> {
        vec![1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    }

    #[test]
    fn inverse_and_projection() {
        let m: M64 = [[2.0, 0.0, 0.0, 1.0], [0.0, 3.0, 0.0, 2.0], [0.0, 0.0, 4.0, 3.0],
                      [0.0, 0.0, 0.0, 1.0]];
        let i = invert(&m).unwrap();
        let e = mul64(&m, &i);
        for r in 0..4 {
            for c in 0..4 {
                assert!((e[r][c] - if r == c { 1.0 } else { 0.0 }).abs() < 1e-12);
            }
        }
        assert!(invert(&[[0.0; 4]; 4]).is_none());
        // view = identity: P = view_proj.
        let vp: Vec<f32> = vec![2.0, 0.0, 0.0, 0.0, 0.0, 2.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.5,
                                0.0, 0.0, -1.0, 0.0];
        let (p, ip) = projection(&vp, &eye()).unwrap();
        assert!((p[0][0] - 2.0).abs() < 1e-12 && (p[3][2] + 1.0).abs() < 1e-12);
        let back = mul64(&p, &ip);
        assert!((back[2][2] - 1.0).abs() < 1e-9);
        // The layout for WGSL: column-major.
        assert_eq!(cols(&m)[3][0], 1.0);
    }

    #[test]
    fn factor_limits() {
        assert_eq!(factor([1.0, 0.0], [1.0, 1.0]), 1.0);
        assert!((factor([0.0, 0.0], [1.0, 0.0]) - AO_MIN).abs() < 1e-6);
        assert!((factor([0.0, 0.0], [0.0, 0.0]) - 1.0).abs() < 1e-6);
        assert!((factor([1.0, -1.0], [0.0, 1.0]) - (1.0 - CAV_DARK)).abs() < 1e-6);
        assert!((factor([1.0, 1.0], [0.0, 1.0]) - (1.0 + CAV_LIGHT)).abs() < 1e-6);
    }

    /// An orthographic G-buffer of a floor (z = -1 in view space, the
    /// camera looks down at it) with a wall at x = 0 for x > 0 that rises
    /// to the camera. One unit = 10 px.
    fn floor_and_step(w: usize, h: usize) -> (GBuf, M64, M64) {
        // Orthographic: x, y in -w/20 .. w/20 view units; depth = -z / 4.
        let sx = 20.0 / w as f64;
        let sy = 20.0 / h as f64;
        let p: M64 = [[sx, 0.0, 0.0, 0.0], [0.0, sy, 0.0, 0.0], [0.0, 0.0, -0.25, 0.0],
                      [0.0, 0.0, 0.0, 1.0]];
        let ip = invert(&p).unwrap();
        let mut gb = GBuf { w, h, depth: vec![1.0; w * h], norm: vec![[0.0; 3]; w * h],
                            on: vec![true; w * h] };
        for y in 0..h {
            for x in 0..w {
                let i = y * w + x;
                // The right half is a block 1 unit higher (nearer).
                let z = if x >= w / 2 { -1.0 } else { -2.0 };
                gb.depth[i] = -z as f32 * 0.25;
                gb.norm[i] = [0.0, 0.0, 1.0];
            }
        }
        (gb, p, ip)
    }

    #[test]
    fn occlusion_at_the_foot_of_a_step() {
        let (gb, p, ip) = floor_and_step(80, 40);
        let fx = Fx { ao: 1.0, cavity: 0.0, reach: 1.5, scale: 1.0 };
        let s = shade(&gb, &p, &ip, fx);
        let at = |x: usize| s[20 * 80 + x][0];
        // The low floor near the step is darker than far from it; the top
        // of the step is open.
        assert!(at(38) < at(5) - 0.15, "foot {} far {}", at(38), at(5));
        assert!(at(5) > 0.95, "far {}", at(5));
        assert!(at(60) > 0.95, "top {}", at(60));
    }

    #[test]
    fn cavity_signs() {
        // A ridge: the normals turn away from each other at x = 20
        // (convex), a valley at x = 60 (concave). All at one depth.
        let (w, h) = (80, 20);
        let p: M64 = [[0.25, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, -0.25, 0.0],
                      [0.0, 0.0, 0.0, 1.0]];
        let ip = invert(&p).unwrap();
        let s2 = 0.5f32.sqrt();
        let mut gb = GBuf { w, h, depth: vec![0.5; w * h], norm: vec![[0.0; 3]; w * h],
                            on: vec![true; w * h] };
        for y in 0..h {
            for x in 0..w {
                gb.norm[y * w + x] = if x < 20 || x >= 60 { [-s2, 0.0, s2] } else { [s2, 0.0, s2] };
            }
        }
        let fx = Fx { ao: 0.0, cavity: 1.0, reach: 0.0, scale: 1.0 };
        let s = shade(&gb, &p, &ip, fx);
        let at = |x: usize| s[10 * w + x][1];
        assert!(at(20) > 0.5, "ridge {}", at(20));
        assert!(at(60) < -0.5, "valley {}", at(60));
        assert_eq!(at(40), 0.0);
        assert_eq!(at(5), 0.0);
    }
}
