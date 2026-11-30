//! Local isotropic remesh of the faces that the repair made (T53).
//!
//! The union cuts input faces along the cut curves, and the hole fill makes
//! new faces. Many of these faces are long and thin. This step makes them
//! near equilateral, only in a region: the changed faces and 2 vertex rings
//! around them. The recipe is the isotropic remesh of Botsch and Kobbelt
//! (2004): split long edges, collapse short edges, flip to valence 6, move
//! each free vertex in its tangent plane and put it back on the input
//! surface. Then an angle cleanup as in Wang et al. (2018): collapse the
//! shortest edge of a face with a small angle, flip or split the longest
//! edge of a face with a large angle.
//!
//! Rules:
//! - The rim of the region and the edges of the region with more or less
//!   than two faces do not change. Their vertices do not move.
//! - Feature edges (dihedral angle above FEATURE_DEG) are not flipped or
//!   split. A vertex on a straight feature line can go by a collapse along
//!   the line. Other feature vertices do not move.
//! - Each change keeps the faces on the input surface (within `tol`), and
//!   it does not turn a face over.
//! - A flip needs two faces in almost one plane (FLIP_DEG): the shape
//!   does not change.

use crate::aabb::TriTree;
use crate::math::*;
use crate::mesh::*;
use std::collections::{HashMap, HashSet};

/// Edges with a dihedral angle above this are feature edges.
const FEATURE_DEG: f64 = 35.0;
/// A flip needs a dihedral angle below this.
const FLIP_DEG: f64 = 10.0;
/// A vertex on a feature line goes only when the line is this straight.
const LINE_DEG: f64 = 15.0;
/// Rounds of split, collapse, flip, move.
const ROUNDS: usize = 5;
/// Rounds of the angle cleanup.
const ANGLE_ROUNDS: usize = 3;
/// Largest projection distance (times the tolerance).
const PROJECT_TOLS: f64 = 20.0;
/// New faces may not be farther from the input than the faces they replace,
/// when these are already off the input (a slack would add up over many
/// changes).
const DEV_SLACK: f64 = 1e-9;
/// Target of the angle cleanup (smallest and largest angle, degrees).
const SMALL_DEG: f64 = 25.0;
const LARGE_DEG: f64 = 120.0;

#[derive(Clone, Debug, Default, PartialEq)]
pub struct RemeshReport {
    pub region_faces: usize,
    pub splits: usize,
    pub collapses: usize,
    pub flips: usize,
    pub moves: usize,
    /// Components of the region, and those put back (new faces crossed).
    pub components: usize,
    pub put_back: usize,
}

struct Work<'a> {
    v: Vec<Vec3>,
    t: Vec<[u32; 3]>,
    alive: Vec<bool>,
    vf: Vec<Vec<u32>>,
    /// Vertex can move and can go (not on the rim, not on a feature).
    free: Vec<bool>,
    /// Vertex can go by a collapse along a feature line.
    line: Vec<bool>,
    in_reg: Vec<bool>,
    feature: HashSet<EdgeKey>,
    locked: HashSet<EdgeKey>,
    /// Edges between vertices of this part that faces outside it use: a
    /// flip or a collapse must not make them again.
    ext: HashSet<EdgeKey>,
    /// Normals of the faces outside this part on its edges.
    ext_normals: HashMap<EdgeKey, Vec<Vec3>>,
    target: Vec<f64>,
    input: &'a TriTree,
    tol: f64,
    rep: RemeshReport,
}

fn tri_normal(p: &[Vec3; 3]) -> Vec3 {
    let n = cross(sub(p[1], p[0]), sub(p[2], p[0]));
    let l = norm(n);
    if l > 0.0 {
        scale(n, 1.0 / l)
    } else {
        [0.0; 3]
    }
}

/// Sample points of a face for the distance to the input: the centroid, a
/// point near each corner (4:1:1) and the edge midpoints.
fn samples(p: &[Vec3; 3]) -> [Vec3; 7] {
    let c = scale(add(add(p[0], p[1]), p[2]), 1.0 / 3.0);
    let near = |i: usize| scale(add(scale(p[i], 4.0), add(p[(i + 1) % 3], p[(i + 2) % 3])), 1.0 / 6.0);
    let mid = |i: usize| scale(add(p[i], p[(i + 1) % 3]), 0.5);
    [c, near(0), near(1), near(2), mid(0), mid(1), mid(2)]
}

/// A new face may turn this much from the face it comes from (cos, 60 deg).
/// A sliver off the surface turns much when its vertex goes onto the
/// surface; folds are kept away by the caller (faces near sharp edges stay).
const TURN_COS: f64 = 0.5;

/// The smallest angle of the new faces is not below the smallest angle of
/// the old faces, or it is at least SMALL_DEG: a change does not make a
/// sliver that was not there.
fn not_worse(new: &[[Vec3; 3]], old: &[[Vec3; 3]]) -> bool {
    let lo = |fs: &[[Vec3; 3]]| fs.iter().map(|p| angles(p).0).fold(180.0, f64::min);
    let n = lo(new);
    n >= SMALL_DEG || n >= lo(old)
}

/// Two neighbor faces with normals farther apart than this (cos) are a fold
/// (about 154 deg). A change may not make one (folds on delta).
const FOLD_LIMIT: f64 = -0.9;

/// Smallest and largest angle of a triangle (degrees).
pub fn angles(p: &[Vec3; 3]) -> (f64, f64) {
    let mut lo = 180.0f64;
    let mut hi = 0.0f64;
    for i in 0..3 {
        let a = sub(p[(i + 1) % 3], p[i]);
        let b = sub(p[(i + 2) % 3], p[i]);
        let l = norm(a) * norm(b);
        let ang = if l > 0.0 { (dot(a, b) / l).clamp(-1.0, 1.0).acos().to_degrees() } else { 0.0 };
        lo = lo.min(ang);
        hi = hi.max(ang);
    }
    (lo, hi)
}

/// Rotate t so that it starts with the directed edge a -> b (None: no such
/// directed edge).
fn rot(t: [u32; 3], a: u32, b: u32) -> Option<[u32; 3]> {
    (0..3).find(|&i| t[i] == a && t[(i + 1) % 3] == b).map(|i| [t[i], t[(i + 1) % 3], t[(i + 2) % 3]])
}

impl<'a> Work<'a> {
    fn pos(&self, t: [u32; 3]) -> [Vec3; 3] {
        [self.v[t[0] as usize], self.v[t[1] as usize], self.v[t[2] as usize]]
    }

    fn edge_faces(&self, a: u32, b: u32) -> Vec<u32> {
        self.vf[a as usize].iter().copied().filter(|&f| self.alive[f as usize] && self.t[f as usize].contains(&b)).collect()
    }

    fn ring(&self, a: u32) -> Vec<u32> {
        let mut r: Vec<u32> = Vec::new();
        for &f in &self.vf[a as usize] {
            if !self.alive[f as usize] {
                continue;
            }
            for &x in &self.t[f as usize] {
                if x != a && !r.contains(&x) {
                    r.push(x);
                }
            }
        }
        r
    }

    fn valence(&self, a: u32) -> i64 {
        self.ring(a).len() as i64
    }

    /// Largest distance of a face from the input (the same 7 sample points
    /// as `on`).
    fn dev(&self, p: &[Vec3; 3]) -> f64 {
        samples(p).iter().map(|&s| self.input.closest(s).1).fold(0.0, f64::max).sqrt()
    }

    /// Put a free vertex that is off the input back on it, when its faces
    /// stay good and their smallest angle stays above half of the old one.
    fn snap(&mut self, x: u32) -> bool {
        if !self.free[x as usize] {
            return false;
        }
        let p0 = self.v[x as usize];
        if self.input.within(p0, 0.1 * self.tol) {
            return false;
        }
        let faces: Vec<u32> = self.vf[x as usize].iter().copied().filter(|&f| self.alive[f as usize]).collect();
        if faces.is_empty() || faces.iter().any(|&f| !self.in_reg[f as usize]) {
            return false;
        }
        let mut n = [0.0; 3];
        for &f in &faces {
            let p = self.pos(self.t[f as usize]);
            n = add(n, cross(sub(p[1], p[0]), sub(p[2], p[0])));
        }
        let ln = norm(n);
        if ln == 0.0 {
            return false;
        }
        let to = self.project(p0, scale(n, 1.0 / ln), self.target[x as usize]);
        if to == p0 {
            return false;
        }
        let old_min = faces.iter().map(|&f| angles(&self.pos(self.t[f as usize])).0).fold(180.0, f64::min);
        let mut new_min = 180.0f64;
        let mut new_faces = Vec::with_capacity(faces.len());
        let mut old_faces = Vec::with_capacity(faces.len());
        let mut new_ids: Vec<([u32; 3], [Vec3; 3])> = Vec::with_capacity(faces.len());
        for &f in &faces {
            let t = self.t[f as usize];
            let old = self.pos(t);
            let mut p = old;
            for i in 0..3 {
                if t[i] == x {
                    p[i] = to;
                }
            }
            new_min = new_min.min(angles(&p).0);
            new_faces.push((p, tri_normal(&old)));
            new_ids.push((t, p));
            old_faces.push(old);
        }
        if new_min < 0.5 * old_min || self.folds(&new_ids, &faces) || !self.fits(&new_faces, &old_faces) {
            return false;
        }
        self.v[x as usize] = to;
        self.rep.moves += 1;
        true
    }

    /// The point on the input nearest to p, on a face with about the normal
    /// `n` (not the other side of a thin wall). p when there is none.
    fn project(&self, p: Vec3, n: Vec3, l: f64) -> Vec3 {
        let r = (PROJECT_TOLS * self.tol).max(0.5 * l);
        self.input.closest_where(p, r * r, |t| dot(tri_normal(t), n) > 0.9).unwrap_or(p)
    }

    /// A new face (ids, positions; u32::MAX = a vertex that is not there yet)
    /// folds onto a face across one of its edges that stays (not in
    /// `replaced`): normals more than ~154 deg apart.
    fn folds(&self, new: &[([u32; 3], [Vec3; 3])], replaced: &[u32]) -> bool {
        let normals: Vec<Vec3> = new.iter().map(|(_, p)| tri_normal(p)).collect();
        for (k, (t, _)) in new.iter().enumerate() {
            let n = normals[k];
            for i in 0..3 {
                let (a, b) = (t[i], t[(i + 1) % 3]);
                // Two new faces on one edge.
                for (j, (u, _)) in new.iter().enumerate() {
                    if j > k && u.contains(&a) && u.contains(&b) && dot(n, normals[j]) < FOLD_LIMIT {
                        return true;
                    }
                }
                if a == u32::MAX || b == u32::MAX {
                    continue;
                }
                for g in self.edge_faces(a, b) {
                    if replaced.contains(&g) {
                        continue;
                    }
                    if dot(n, tri_normal(&self.pos(self.t[g as usize]))) < FOLD_LIMIT {
                        return true;
                    }
                }
                // A face outside this part on the edge.
                if let Some(ms) = self.ext_normals.get(&ekey(a, b)) {
                    if ms.iter().any(|&m| dot(n, m) < FOLD_LIMIT) {
                        return true;
                    }
                }
            }
        }
        false
    }

    /// The 7 sample points of the face are within `r` of the input.
    fn on(&self, p: &[Vec3; 3], r: f64) -> bool {
        samples(p).iter().all(|&s| self.input.within(s, r))
    }

    /// New faces (each with the normal of the face it comes from) can
    /// replace the `old` faces: each has an area, is not turned, and is
    /// within the tolerance of the input, or not farther than the old faces.
    fn fits(&self, new: &[([Vec3; 3], Vec3)], old: &[[Vec3; 3]]) -> bool {
        for (p, n) in new {
            if tri_area(p[0], p[1], p[2]) <= 0.0 || dot(tri_normal(p), *n) <= TURN_COS {
                return false;
            }
        }
        if new.iter().all(|(p, _)| self.on(p, self.tol)) {
            return true;
        }
        let o = old.iter().map(|p| self.dev(p)).fold(0.0, f64::max);
        if o <= self.tol {
            return false;
        }
        new.iter().all(|(p, _)| self.on(p, o * (1.0 + DEV_SLACK)))
    }

    fn len(&self, a: u32, b: u32) -> f64 {
        dist(self.v[a as usize], self.v[b as usize])
    }

    fn lt(&self, a: u32, b: u32) -> f64 {
        self.target[a as usize].min(self.target[b as usize])
    }

    fn region_edges(&self) -> Vec<EdgeKey> {
        let mut e: Vec<EdgeKey> = Vec::new();
        for (f, t) in self.t.iter().enumerate() {
            if self.alive[f] && self.in_reg[f] {
                for i in 0..3 {
                    e.push(ekey(t[i], t[(i + 1) % 3]));
                }
            }
        }
        e.sort_unstable();
        e.dedup();
        e
    }

    fn remove_vf(&mut self, x: u32, f: u32) {
        self.vf[x as usize].retain(|&g| g != f);
    }

    fn add_vf(&mut self, x: u32, f: u32) {
        if !self.vf[x as usize].contains(&f) {
            self.vf[x as usize].push(f);
        }
    }

    /// The two faces of an inner region edge, as [a, b, c] and [b, a, d].
    fn pair(&self, a: u32, b: u32) -> Option<(u32, [u32; 3], u32, [u32; 3])> {
        let fs = self.edge_faces(a, b);
        if fs.len() != 2 || !fs.iter().all(|&f| self.in_reg[f as usize]) {
            return None;
        }
        let (f1, f2) = (fs[0], fs[1]);
        if let (Some(t1), Some(t2)) = (rot(self.t[f1 as usize], a, b), rot(self.t[f2 as usize], b, a)) {
            Some((f1, t1, f2, t2))
        } else if let (Some(t1), Some(t2)) = (rot(self.t[f2 as usize], a, b), rot(self.t[f1 as usize], b, a)) {
            Some((f2, t1, f1, t2))
        } else {
            None
        }
    }

    fn split(&mut self, a: u32, b: u32) -> bool {
        // A feature edge can be split at its midpoint: the new vertex is on
        // the feature line. Other locked edges stay.
        let on_line = self.feature.contains(&ekey(a, b));
        if self.locked.contains(&ekey(a, b)) && !on_line {
            return false;
        }
        let Some((f1, t1, f2, t2)) = self.pair(a, b) else { return false };
        let (c, d) = (t1[2], t2[2]);
        let (pa, pb) = (self.v[a as usize], self.v[b as usize]);
        let m0 = scale(add(pa, pb), 0.5);
        let (n1, n2) = (tri_normal(&self.pos(t1)), tri_normal(&self.pos(t2)));
        // A fold (two faces almost on each other) is not split: each split
        // would add two folded faces.
        if on_line && dot(n1, n2) < -0.5 {
            return false;
        }
        let (pc, pd) = (self.v[c as usize], self.v[d as usize]);
        let mut at = None;
        let old = [self.pos(t1), self.pos(t2)];
        let cands = if on_line { vec![m0] } else { vec![self.project(m0, scale(add(n1, n2), 0.5), self.lt(a, b)), m0] };
        for m in cands {
            let new = [([pa, m, pc], n1), ([m, pb, pc], n1), ([pb, m, pd], n2), ([m, pa, pd], n2)];
            let ids = [([a, u32::MAX, c], new[0].0), ([u32::MAX, b, c], new[1].0), ([b, u32::MAX, d], new[2].0), ([u32::MAX, a, d], new[3].0)];
            if not_worse(&new.map(|x| x.0), &old) && !self.folds(&ids, &[f1, f2]) && self.fits(&new, &old) {
                at = Some(m);
                break;
            }
        }
        let Some(m) = at else { return false };
        let mi = self.v.len() as u32;
        self.v.push(m);
        self.free.push(!on_line);
        self.line.push(on_line);
        if on_line {
            for k in [ekey(a, b)] {
                self.feature.remove(&k);
                self.locked.remove(&k);
            }
            for k in [ekey(a, mi), ekey(mi, b)] {
                self.feature.insert(k);
                self.locked.insert(k);
            }
        }
        self.target.push(self.lt(a, b));
        let (g1, g2) = (self.t.len() as u32, self.t.len() as u32 + 1);
        self.t[f1 as usize] = [a, mi, c];
        self.t.push([mi, b, c]);
        self.t[f2 as usize] = [b, mi, d];
        self.t.push([mi, a, d]);
        self.alive.extend([true, true]);
        self.in_reg.extend([true, true]);
        self.vf.push(vec![f1, g1, f2, g2]);
        self.remove_vf(b, f1);
        self.add_vf(b, g1);
        self.remove_vf(a, f2);
        self.add_vf(a, g2);
        self.add_vf(c, g1);
        self.add_vf(d, g2);
        self.rep.splits += 1;
        true
    }

    /// Remove b: its faces go to a.
    fn collapse(&mut self, a: u32, b: u32) -> bool {
        let e = ekey(a, b);
        let along_line = self.feature.contains(&e);
        if along_line {
            if !self.line[b as usize] {
                return false;
            }
        } else if !self.free[b as usize] || self.locked.contains(&e) {
            return false;
        }
        let Some((f1, t1, f2, t2)) = self.pair(a, b) else { return false };
        let (c, d) = (t1[2], t2[2]);
        if c == d {
            return false;
        }
        if self.vf[b as usize].iter().any(|&f| self.alive[f as usize] && !self.in_reg[f as usize]) {
            return false;
        }
        // Link condition: the common neighbors are only c and d.
        let ra = self.ring(a);
        let rb = self.ring(b);
        let common: Vec<u32> = ra.iter().copied().filter(|x| rb.contains(x)).collect();
        if common.len() != 2 || !common.contains(&c) || !common.contains(&d) {
            return false;
        }
        if rb.iter().any(|&x| x != a && self.ext.contains(&ekey(a, x))) {
            return false;
        }
        if self.valence(c) <= 3 || self.valence(d) <= 3 {
            return false;
        }
        // A feature vertex b on a line: the line goes on from a to the
        // other end of the line at b.
        let mut line_end = None;
        if along_line {
            let fe: Vec<u32> = rb.iter().copied().filter(|&x| self.feature.contains(&ekey(b, x))).collect();
            if fe.len() != 2 {
                return false;
            }
            let o = if fe[0] == a { fe[1] } else { fe[0] };
            let (u, w) = (sub(self.v[a as usize], self.v[b as usize]), sub(self.v[o as usize], self.v[b as usize]));
            let l = norm(u) * norm(w);
            if l == 0.0 || (dot(u, w) / l) > -(LINE_DEG.to_radians().cos()) {
                return false;
            }
            line_end = Some(o);
        } else if rb.iter().any(|&x| self.feature.contains(&ekey(b, x)) || self.locked.contains(&ekey(b, x))) {
            return false;
        }
        let pa = self.v[a as usize];
        let lmax = 4.0 / 3.0 * self.lt(a, b);
        let faces: Vec<u32> =
            self.vf[b as usize].iter().copied().filter(|&f| self.alive[f as usize] && f != f1 && f != f2).collect();
        let mut new_faces = Vec::with_capacity(faces.len());
        let mut new_ids: Vec<([u32; 3], [Vec3; 3])> = Vec::with_capacity(faces.len());
        for &f in &faces {
            let old = self.t[f as usize];
            let new = old.map(|x| if x == b { a } else { x });
            for &x in &new {
                if x != a && dist(pa, self.v[x as usize]) > lmax {
                    return false;
                }
            }
            new_faces.push((self.pos(new), tri_normal(&self.pos(old))));
            new_ids.push((new, self.pos(new)));
        }
        let old: Vec<[Vec3; 3]> =
            self.vf[b as usize].iter().filter(|&&f| self.alive[f as usize]).map(|&f| self.pos(self.t[f as usize])).collect();
        let repl: Vec<u32> = self.vf[b as usize].iter().copied().filter(|&f| self.alive[f as usize]).collect();
        if !not_worse(&new_faces.iter().map(|x| x.0).collect::<Vec<_>>(), &old) || self.folds(&new_ids, &repl) || !self.fits(&new_faces, &old) {
            return false;
        }
        // Apply.
        self.alive[f1 as usize] = false;
        self.alive[f2 as usize] = false;
        for &f in &faces {
            let t = &mut self.t[f as usize];
            for x in t.iter_mut() {
                if *x == b {
                    *x = a;
                }
            }
            self.add_vf(a, f);
        }
        for x in [a, c, d] {
            self.remove_vf(x, f1);
            self.remove_vf(x, f2);
        }
        self.vf[b as usize].clear();
        self.free[b as usize] = false;
        self.line[b as usize] = false;
        if let Some(o) = line_end {
            for k in [ekey(a, b), ekey(b, o)] {
                self.feature.remove(&k);
                self.locked.remove(&k);
            }
            self.feature.insert(ekey(a, o));
            self.locked.insert(ekey(a, o));
        }
        self.rep.collapses += 1;
        true
    }

    /// Flip edge a-b. `mode` 0: when the valence gets better; 1: when the
    /// smallest angle gets larger.
    fn flip(&mut self, a: u32, b: u32, mode: u8) -> bool {
        if self.locked.contains(&ekey(a, b)) {
            return false;
        }
        let Some((f1, t1, f2, t2)) = self.pair(a, b) else { return false };
        let (c, d) = (t1[2], t2[2]);
        if c == d || self.ext.contains(&ekey(c, d)) || self.ring(c).contains(&d) {
            return false;
        }
        let (p1, p2) = (self.pos(t1), self.pos(t2));
        let (n1, n2) = (tri_normal(&p1), tri_normal(&p2));
        if dot(n1, n2) < FLIP_DEG.to_radians().cos() {
            return false;
        }
        let (q1, q2) = (self.pos([a, d, c]), self.pos([d, b, c]));
        let avg = scale(add(n1, n2), 0.5);
        if dot(tri_normal(&q1), avg) < 0.9 || dot(tri_normal(&q2), avg) < 0.9 {
            return false;
        }
        let gain = match mode {
            0 => {
                let opt = |x: u32| if self.free[x as usize] { 6 } else { 4 };
                let dv = |x: u32, delta: i64| {
                    let v = self.valence(x);
                    let o = opt(x);
                    ((v - o) * (v - o), (v + delta - o) * (v + delta - o))
                };
                let (mut before, mut after) = (0, 0);
                for (x, delta) in [(a, -1), (b, -1), (c, 1), (d, 1)] {
                    let (p, q) = dv(x, delta);
                    before += p;
                    after += q;
                }
                after < before && self.valence(a) > 3 && self.valence(b) > 3
            }
            _ => {
                let old = angles(&p1).0.min(angles(&p2).0);
                let new = angles(&q1).0.min(angles(&q2).0);
                new > old + 1.0 && self.valence(a) > 3 && self.valence(b) > 3
            }
        };
        if !gain
            || (mode == 0 && !not_worse(&[q1, q2], &[p1, p2]))
            || self.folds(&[([a, d, c], q1), ([d, b, c], q2)], &[f1, f2])
            || !self.fits(&[(q1, avg), (q2, avg)], &[p1, p2])
        {
            return false;
        }
        self.t[f1 as usize] = [a, d, c];
        self.t[f2 as usize] = [d, b, c];
        self.remove_vf(b, f1);
        self.add_vf(d, f1);
        self.remove_vf(a, f2);
        self.add_vf(c, f2);
        self.rep.flips += 1;
        true
    }

    /// Move a free vertex to the mean of its ring in its tangent plane,
    /// then onto the input.
    fn relax(&mut self, x: u32) -> bool {
        if !self.free[x as usize] {
            return false;
        }
        let faces: Vec<u32> = self.vf[x as usize].iter().copied().filter(|&f| self.alive[f as usize]).collect();
        if faces.is_empty() || faces.iter().any(|&f| !self.in_reg[f as usize]) {
            return false;
        }
        let ring = self.ring(x);
        let mut c = [0.0; 3];
        for &r in &ring {
            c = add(c, self.v[r as usize]);
        }
        c = scale(c, 1.0 / ring.len() as f64);
        let mut n = [0.0; 3];
        for &f in &faces {
            let p = self.pos(self.t[f as usize]);
            n = add(n, cross(sub(p[1], p[0]), sub(p[2], p[0])));
        }
        let ln = norm(n);
        if ln == 0.0 {
            return false;
        }
        let n = scale(n, 1.0 / ln);
        let p0 = self.v[x as usize];
        let d = sub(c, p0);
        let moved = add(p0, sub(d, scale(n, dot(d, n))));
        let to = self.project(moved, n, self.target[x as usize]);
        // The faces must stay good, and their smallest angle must not get
        // smaller.
        let old_min = faces.iter().map(|&f| angles(&self.pos(self.t[f as usize])).0).fold(180.0, f64::min);
        let mut new_min = 180.0f64;
        let mut new_faces = Vec::with_capacity(faces.len());
        let mut old_faces = Vec::with_capacity(faces.len());
        let mut new_ids: Vec<([u32; 3], [Vec3; 3])> = Vec::with_capacity(faces.len());
        for &f in &faces {
            let t = self.t[f as usize];
            let old = self.pos(t);
            let mut p = old;
            for i in 0..3 {
                if t[i] == x {
                    p[i] = to;
                }
            }
            new_min = new_min.min(angles(&p).0);
            new_faces.push((p, tri_normal(&old)));
            new_ids.push((t, p));
            old_faces.push(old);
        }
        if new_min < old_min || self.folds(&new_ids, &faces) || !self.fits(&new_faces, &old_faces) {
            return false;
        }
        self.v[x as usize] = to;
        self.rep.moves += 1;
        true
    }

    fn region_vertices(&self) -> Vec<u32> {
        let mut vs: Vec<u32> = Vec::new();
        for (f, t) in self.t.iter().enumerate() {
            if self.alive[f] && self.in_reg[f] {
                vs.extend_from_slice(t);
            }
        }
        vs.sort_unstable();
        vs.dedup();
        vs
    }

    fn nm(&self, what: &str) {
        if std::env::var_os("MESHFIX_REMESH_CHECK").is_none() {
            return;
        }
        let mut c: HashMap<EdgeKey, usize> = HashMap::new();
        for (f, t) in self.t.iter().enumerate() {
            if self.alive[f] {
                for i in 0..3 {
                    *c.entry(ekey(t[i], t[(i + 1) % 3])).or_default() += 1;
                }
            }
        }
        let n = c.values().filter(|&&k| k > 2).count();
        if n > 0 {
            eprintln!("remesh: {n} nm edges after {what}");
        }
    }

    fn run(&mut self) {
        for _ in 0..ROUNDS {
            for x in self.region_vertices() {
                self.snap(x);
            }
            for (a, b) in self.region_edges() {
                if self.len(a, b) > 4.0 / 3.0 * self.lt(a, b) {
                    self.split(a, b);
                }
            }
            self.nm("split");
            for (a, b) in self.region_edges() {
                if !self.edge_faces(a, b).is_empty() && self.len(a, b) < 0.8 * self.lt(a, b) {
                    let _ = self.collapse(a, b) || self.collapse(b, a);
                }
            }
            self.nm("collapse");
            for (a, b) in self.region_edges() {
                self.flip(a, b, 0);
            }
            self.nm("flip");
            for x in self.region_vertices() {
                self.relax(x);
            }
        }
        for _ in 0..ANGLE_ROUNDS {
            let faces: Vec<usize> = (0..self.t.len()).filter(|&f| self.alive[f] && self.in_reg[f]).collect();
            for f in faces {
                if !self.alive[f] {
                    continue;
                }
                let t = self.t[f];
                let p = self.pos(t);
                let (lo, hi) = angles(&p);
                if lo >= SMALL_DEG && hi <= LARGE_DEG {
                    continue;
                }
                // Edges by length.
                let mut es: Vec<(f64, u32, u32)> = (0..3).map(|i| (self.len(t[i], t[(i + 1) % 3]), t[i], t[(i + 1) % 3])).collect();
                es.sort_by(|x, y| x.0.total_cmp(&y.0));
                if lo < SMALL_DEG {
                    let (_, a, b) = es[0];
                    if self.collapse(a, b) || self.collapse(b, a) {
                        continue;
                    }
                }
                // Flip an edge (longest first) when the smallest angle gets
                // larger; else split the longest edge of a large angle.
                if es.iter().rev().any(|&(_, a, b)| self.flip(a, b, 1)) {
                    continue;
                }
                // A large angle, or a small angle that a collapse or a flip
                // did not remove (a fan face next to a fixed sharp edge):
                // split a long edge. The new vertex inside the fan can then
                // move, and the flips can take the fan apart.
                if hi > LARGE_DEG || lo < SMALL_DEG {
                    let _ = self.split(es[2].1, es[2].2) || self.split(es[1].1, es[1].2);
                }
            }
            for x in self.region_vertices() {
                self.relax(x);
            }
        }
    }
}

/// The result of the remesh of one component: its faces (local vertex ids),
/// the new positions of its original vertices that moved, and its new
/// vertices.
struct CompOut {
    l2g: Vec<u32>,
    moved: Vec<(u32, Vec3)>,
    new_v: Vec<Vec3>,
    tris: Vec<[u32; 3]>,
    rep: RemeshReport,
}

/// Remesh the region: the faces with `changed` set and `rings` vertex rings
/// around them, without the faces with `forbid` set. `tol`: largest
/// distance of a face from the input. `cell`: the region is cut into
/// components of at most this size (the edges between them stay); the
/// components are remeshed in parallel, and a component whose new faces
/// cross other faces is put back as it was. The caller checks the result.
pub fn local_remesh(
    mesh: &mut Mesh,
    input: &TriTree,
    changed: &[bool],
    forbid: &[bool],
    rings: usize,
    tol: f64,
    cell: f64,
    offset: f64,
) -> RemeshReport {
    use rayon::prelude::*;
    let t0 = std::time::Instant::now();
    let tm = |what: &str| {
        if std::env::var_os("MESHFIX_TIMING").is_some() {
            eprintln!("remesh time {what}: {:.2} s", t0.elapsed().as_secs_f64());
        }
    };
    let nv = mesh.vertices.len();
    let nf = mesh.triangles.len();
    let mut vf: Vec<Vec<u32>> = vec![Vec::new(); nv];
    for (f, t) in mesh.triangles.iter().enumerate() {
        for &x in t {
            vf[x as usize].push(f as u32);
        }
    }
    // Region: changed faces + rings, without the forbidden faces.
    let mut in_reg: Vec<bool> = changed.to_vec();
    for _ in 0..rings {
        let mut mark = vec![false; nv];
        for (f, t) in mesh.triangles.iter().enumerate() {
            if in_reg[f] {
                for &x in t {
                    mark[x as usize] = true;
                }
            }
        }
        for (f, t) in mesh.triangles.iter().enumerate() {
            if t.iter().any(|&x| mark[x as usize]) {
                in_reg[f] = true;
            }
        }
    }
    for (f, r) in in_reg.iter_mut().enumerate() {
        if forbid.get(f).copied().unwrap_or(false) {
            *r = false;
        }
    }
    // Components: region faces joined by edges with two region faces in one
    // cell of the grid.
    let lo = mesh.bbox().map_or([0.0; 3], |b| b.0);
    let cell_of = |f: usize| {
        let [a, b, c] = mesh.tri_pos(f);
        let m = scale(add(add(a, b), c), 1.0 / 3.0);
        [0, 1, 2].map(|k| ((m[k] - lo[k] + offset) / cell).floor() as i64)
    };
    let cells: Vec<[i64; 3]> = (0..nf).map(|f| if in_reg[f] { cell_of(f) } else { [0; 3] }).collect();
    let ef = mesh.edge_faces();
    let mut par: Vec<u32> = (0..nf as u32).collect();
    fn find(p: &mut [u32], mut x: u32) -> u32 {
        while p[x as usize] != x {
            p[x as usize] = p[p[x as usize] as usize];
            x = p[x as usize];
        }
        x
    }
    for fs in ef.values() {
        if fs.len() == 2 && in_reg[fs[0] as usize] && in_reg[fs[1] as usize] && cells[fs[0] as usize] == cells[fs[1] as usize] {
            let (a, b) = (find(&mut par, fs[0]), find(&mut par, fs[1]));
            if a != b {
                par[a.max(b) as usize] = a.min(b);
            }
        }
    }
    let mut comp = vec![u32::MAX; nf];
    let mut comps: Vec<Vec<u32>> = Vec::new();
    {
        let mut id: HashMap<u32, u32> = HashMap::new();
        for f in 0..nf {
            if !in_reg[f] {
                continue;
            }
            let r = find(&mut par, f as u32);
            let c = *id.entry(r).or_insert_with(|| {
                comps.push(Vec::new());
                (comps.len() - 1) as u32
            });
            comp[f] = c;
            comps[c as usize].push(f as u32);
        }
    }
    // Locked edges and fixed vertices: open and non-manifold edges, the rim
    // of the region and the edges between components. Feature edges.
    let mut feature: HashSet<EdgeKey> = HashSet::new();
    let mut locked: HashSet<EdgeKey> = HashSet::new();
    let mut fixed = vec![false; nv];
    let fn_ = |f: u32| tri_normal(&mesh.tri_pos(f as usize));
    for (&(a, b), fs) in &ef {
        let reg = fs.iter().filter(|&&f| in_reg[f as usize]).count();
        if reg == 0 {
            continue;
        }
        if fs.len() != 2 || reg != fs.len() || comp[fs[0] as usize] != comp[fs[1] as usize] {
            locked.insert((a, b));
            fixed[a as usize] = true;
            fixed[b as usize] = true;
        } else if dot(fn_(fs[0]), fn_(fs[1])) < FEATURE_DEG.to_radians().cos() {
            feature.insert((a, b));
            locked.insert((a, b));
        }
    }
    // A vertex of faces of two components or of a face outside the region.
    for x in 0..nv {
        let mut c0 = None;
        for &f in &vf[x] {
            let c = comp[f as usize];
            if c == u32::MAX {
                fixed[x] = true;
                break;
            }
            match c0 {
                None => c0 = Some(c),
                Some(d) if d != c => {
                    fixed[x] = true;
                    break;
                }
                _ => {}
            }
        }
    }
    // Feature vertices: on a line (2 feature edges) or a corner (other).
    let mut fdeg: HashMap<u32, u32> = HashMap::new();
    for &(a, b) in &feature {
        *fdeg.entry(a).or_default() += 1;
        *fdeg.entry(b).or_default() += 1;
    }
    let mut free = vec![false; nv];
    let mut line = vec![false; nv];
    for x in 0..nv {
        if vf[x].is_empty() || fixed[x] {
            continue;
        }
        match fdeg.get(&(x as u32)) {
            None => free[x] = true,
            Some(2) => line[x] = true,
            _ => {}
        }
    }
    tm("setup");
    let target = target_lengths(mesh, &vf, changed, &in_reg);
    tm("target");
    // Remesh each component alone, in parallel.
    // Large parts first, one part per task: the parts differ much in size.
    let mut order: Vec<usize> = (0..comps.len()).collect();
    order.sort_by_key(|&i| std::cmp::Reverse(comps[i].len()));
    let mut outs_ord: Vec<(usize, CompOut)> = order
        .par_iter()
        .with_max_len(1)
        .map(|&ci| (ci, &comps[ci]))
        .map(|(ci, faces)| (ci, {
            let mut g2l: HashMap<u32, u32> = HashMap::new();
            let mut l2g: Vec<u32> = Vec::new();
            let mut t: Vec<[u32; 3]> = Vec::with_capacity(faces.len());
            for &f in faces {
                let tri = mesh.triangles[f as usize].map(|x| {
                    *g2l.entry(x).or_insert_with(|| {
                        l2g.push(x);
                        (l2g.len() - 1) as u32
                    })
                });
                t.push(tri);
            }
            let n = l2g.len();
            let mut lvf: Vec<Vec<u32>> = vec![Vec::new(); n];
            for (f, tri) in t.iter().enumerate() {
                for &x in tri {
                    lvf[x as usize].push(f as u32);
                }
            }
            let mut lfeat: HashSet<EdgeKey> = HashSet::new();
            let mut llock: HashSet<EdgeKey> = HashSet::new();
            for tri in &t {
                for i in 0..3 {
                    let (a, b) = (tri[i], tri[(i + 1) % 3]);
                    let g = ekey(l2g[a as usize], l2g[b as usize]);
                    if feature.contains(&g) {
                        lfeat.insert(ekey(a, b));
                    }
                    if locked.contains(&g) {
                        llock.insert(ekey(a, b));
                    }
                }
            }
            // Edges of faces outside this part between two of its vertices.
            let own: HashSet<u32> = faces.iter().copied().collect();
            let mut ext: HashSet<EdgeKey> = HashSet::new();
            let mut ext_normals: HashMap<EdgeKey, Vec<Vec3>> = HashMap::new();
            for (&g, &l) in &g2l {
                if !fixed[g as usize] {
                    continue;
                }
                for &f in &vf[g as usize] {
                    if own.contains(&f) {
                        continue;
                    }
                    for &y in &mesh.triangles[f as usize] {
                        if let Some(&ly) = g2l.get(&y) {
                            if ly != l {
                                ext.insert(ekey(l, ly));
                                let nn = tri_normal(&mesh.tri_pos(f as usize));
                                let e = ext_normals.entry(ekey(l, ly)).or_insert_with(Vec::new);
                                if !e.contains(&nn) {
                                    e.push(nn);
                                }
                            }
                        }
                    }
                }
            }
            let nt = t.len();
            let mut w = Work {
                v: l2g.iter().map(|&g| mesh.vertices[g as usize]).collect(),
                t,
                alive: vec![true; nt],
                vf: lvf,
                free: l2g.iter().map(|&g| free[g as usize]).collect(),
                line: l2g.iter().map(|&g| line[g as usize]).collect(),
                in_reg: vec![true; nt],
                feature: lfeat,
                locked: llock,
                ext,
                ext_normals,
                target: l2g.iter().map(|&g| target[g as usize]).collect(),
                input,
                tol,
                rep: RemeshReport { region_faces: nt, ..Default::default() },
            };
            w.run();
            let moved: Vec<(u32, Vec3)> = (0..n)
                .filter(|&i| w.v[i] != mesh.vertices[l2g[i] as usize])
                .map(|i| (l2g[i], w.v[i]))
                .collect();
            let new_v = w.v[n..].to_vec();
            let tris: Vec<[u32; 3]> = w.t.iter().zip(&w.alive).filter(|(_, &a)| a).map(|(t, _)| *t).collect();
            CompOut { l2g, moved, new_v, tris, rep: w.rep }
        }))
        .collect();
    outs_ord.sort_by_key(|x| x.0);
    let outs: Vec<CompOut> = outs_ord.into_iter().map(|x| x.1).collect();
    tm("parts");
    // Put the components together. A component whose new faces cross other
    // faces is put back as it was (4 rounds at most).
    let old_keys: HashSet<[u64; 9]> = (0..nf).map(|f| crate::planar::face_key(mesh, f)).collect();
    let assemble = |use_c: &[bool]| -> (Mesh, Vec<u32>) {
        let mut v = mesh.vertices.clone();
        let mut t: Vec<[u32; 3]> = Vec::with_capacity(nf);
        let mut owner: Vec<u32> = Vec::with_capacity(nf);
        for f in 0..nf {
            if comp[f] == u32::MAX || !use_c[comp[f] as usize] {
                t.push(mesh.triangles[f]);
                owner.push(u32::MAX);
            }
        }
        for (c, o) in outs.iter().enumerate() {
            if !use_c[c] {
                continue;
            }
            for &(g, p) in &o.moved {
                v[g as usize] = p;
            }
            let base = v.len() as u32;
            v.extend_from_slice(&o.new_v);
            let n = o.l2g.len() as u32;
            for tri in &o.tris {
                t.push(tri.map(|x| if x < n { o.l2g[x as usize] } else { base + (x - n) }));
                owner.push(c as u32);
            }
        }
        (Mesh::new(v, t), owner)
    };
    let mut use_c = vec![true; outs.len()];
    let mut result = assemble(&use_c);
    for _ in 0..4 {
        let (m, owner) = &result;
        let active: Vec<bool> = (0..m.triangles.len())
            .map(|f| owner[f] != u32::MAX && !old_keys.contains(&crate::planar::face_key(m, f)))
            .collect();
        let pairs = crate::alphawrap::crossing_pairs_opt(m, Some(&active), false);
        if pairs.is_empty() {
            break;
        }
        for (f, g) in pairs {
            for h in [f, g] {
                let c = owner[h as usize];
                if c != u32::MAX {
                    use_c[c as usize] = false;
                }
            }
        }
        result = assemble(&use_c);
    }
    tm("assemble");
    let mut rep = RemeshReport { region_faces: in_reg.iter().filter(|&&r| r).count(), ..Default::default() };
    for (o, &u) in outs.iter().zip(&use_c) {
        if u {
            rep.splits += o.rep.splits;
            rep.collapses += o.rep.collapses;
            rep.flips += o.rep.flips;
            rep.moves += o.rep.moves;
        }
    }
    rep.components = outs.len();
    rep.put_back = use_c.iter().filter(|&&u| !u).count();
    *mesh = result.0;
    mesh.compact();
    rep
}

/// Target edge length at each vertex. At a vertex of a face that did not
/// change: the mean length of its edges in such faces (the size of the
/// input mesh there). Other vertices get the mean of their known neighbors,
/// ring by ring. Then 2 passes of averaging over the ring in the region.
fn target_lengths(mesh: &Mesh, vf: &[Vec<u32>], changed: &[bool], in_reg: &[bool]) -> Vec<f64> {
    let nv = mesh.vertices.len();
    let mut reg_v = vec![false; nv];
    for (f, t) in mesh.triangles.iter().enumerate() {
        if in_reg[f] {
            for &x in t {
                reg_v[x as usize] = true;
            }
        }
    }
    let mut target = vec![f64::NAN; nv];
    for x in 0..nv {
        let (mut s, mut k) = (0.0, 0);
        for &f in &vf[x] {
            if changed[f as usize] {
                continue;
            }
            let p = mesh.tri_pos(f as usize);
            for i in 0..3 {
                s += dist(p[i], p[(i + 1) % 3]);
                k += 1;
            }
        }
        if k > 0 {
            target[x] = s / k as f64;
        }
    }
    let nbrs = |x: usize| -> Vec<usize> {
        let mut r: Vec<usize> = Vec::new();
        for &f in &vf[x] {
            for &y in &mesh.triangles[f as usize] {
                if y as usize != x && !r.contains(&(y as usize)) {
                    r.push(y as usize);
                }
            }
        }
        r
    };
    loop {
        let old = target.clone();
        let mut set = 0;
        for x in 0..nv {
            if !old[x].is_nan() || vf[x].is_empty() {
                continue;
            }
            let known: Vec<f64> = nbrs(x).into_iter().map(|y| old[y]).filter(|l| !l.is_nan()).collect();
            if !known.is_empty() {
                target[x] = known.iter().sum::<f64>() / known.len() as f64;
                set += 1;
            }
        }
        if set == 0 {
            break;
        }
    }
    // A part with only changed faces: the mean edge length of all faces.
    let mean_all = {
        let (mut s, mut k) = (0.0, 0usize);
        for f in 0..mesh.triangles.len() {
            let p = mesh.tri_pos(f);
            for i in 0..3 {
                s += dist(p[i], p[(i + 1) % 3]);
                k += 1;
            }
        }
        if k > 0 {
            s / k as f64
        } else {
            1.0
        }
    };
    for l in target.iter_mut() {
        if l.is_nan() {
            *l = mean_all;
        }
    }
    for _ in 0..2 {
        let old = target.clone();
        for x in 0..nv {
            if !reg_v[x] {
                continue;
            }
            let n = nbrs(x);
            target[x] = (old[x] + n.iter().map(|&y| old[y]).sum::<f64>()) / (1 + n.len()) as f64;
        }
    }
    target
}
