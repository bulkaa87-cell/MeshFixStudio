// foamview: the screen-space shade of the layers that have effects
// (Renderer.set_effects): ambient occlusion and cavity, computed for each
// pixel from the normals and the depth of those layers. The shade does not
// depend on the triangles of the mesh: long, thin triangles of a CAD mesh
// give the same picture as a fine mesh.
//
// The passes, each of the size of the frame:
//   1. geometry (shaders.wgsl, fs_gbuf / fs_gbuf_s): the view-space normal
//      of the layers with effects (0..1, a = 1 on the layers) and their
//      depth;
//   2. fs_effects: r = ambient occlusion (1 = open), g = cavity as
//      0.5 + value / 2 (> 0.5 convex, < 0.5 concave), a = 1 on the layers;
//   3. fs_blur: r and g smoothed over the same surface;
//   4. the frame: the colour of a layer with effects times fx_factor
//      (shaders.wgsl).
// cpu.rs (through fx.rs) does the same steps for the CPU renderer. Keep the
// constants and the steps of the two equal.

struct Globals {
    view_proj: mat4x4<f32>,
    view: mat4x4<f32>,
    viewport: vec4<f32>,
    bg_top: vec4<f32>,
    bg_bottom: vec4<f32>,
    proj: mat4x4<f32>,
    inv_proj: mat4x4<f32>,
    // x: ambient occlusion amount, y: cavity amount (0 = off), z: the reach
    // of the occlusion in world units, w: device pixels per logical pixel.
    fx: vec4<f32>,
    // The section plane (shaders.wgsl); not used here.
    clip: vec4<f32>,
};

@group(0) @binding(0) var<uniform> g: Globals;
// The depth (0..1), packed in 8-bit channels (gbuf_out in shaders.wgsl).
@group(1) @binding(0) var g_depth: texture_2d<f32>;
@group(1) @binding(1) var g_norm: texture_2d<f32>;
@group(1) @binding(2) var g_raw: texture_2d<f32>;

// Keep equal to fx.rs.
const AO_SAMPLES: i32 = 16;
// A hit must be this part of the reach in front of the sample point (no
// shade of a flat face on itself).
const AO_BIAS: f32 = 0.03;
// The nearest sample point, as a part of the reach.
const AO_NEAR: f32 = 0.15;
// Cavity: no shade below this change of the normal (the facets of a
// curved surface), then this gain.
const CAV_DEAD: f32 = 0.12;
const CAV_GAIN: f32 = 2.0;
// A neighbour pixel is on the same surface when it is nearer to the plane
// of the pixel than this many pixel sizes (cavity: times the step).
const CAV_PLANE: f32 = 3.0;
const BLUR_PLANE: f32 = 1.5;

struct FullOut {
    @builtin(position) pos: vec4<f32>,
};

@vertex
fn vs_full(@builtin(vertex_index) vi: u32) -> FullOut {
    var xy = array<vec2<f32>, 3>(vec2<f32>(-1.0, -1.0), vec2<f32>(3.0, -1.0),
                                 vec2<f32>(-1.0, 3.0));
    var o: FullOut;
    o.pos = vec4<f32>(xy[vi], 0.0, 1.0);
    return o;
}

fn frame_size() -> vec2<i32> {
    return vec2<i32>(textureDimensions(g_norm));
}

fn inside(p: vec2<i32>) -> bool {
    let s = frame_size();
    return p.x >= 0 && p.y >= 0 && p.x < s.x && p.y < s.y;
}

// The view-space point of pixel p at the depth d (0..1).
fn view_at(p: vec2<i32>, d: f32) -> vec3<f32> {
    let s = vec2<f32>(frame_size());
    let uv = (vec2<f32>(p) + vec2<f32>(0.5, 0.5)) / s;
    let c = g.inv_proj * vec4<f32>(uv.x * 2.0 - 1.0, 1.0 - uv.y * 2.0, d, 1.0);
    return c.xyz / c.w;
}

// The size of one pixel in view units at the view-space point v.
fn pixel_size(v: vec3<f32>) -> f32 {
    let c = g.proj * vec4<f32>(v, 1.0);
    return 2.0 * abs(c.w) / (max(abs(g.proj[1][1]), 1e-20) * f32(frame_size().y));
}

// The depth 0..1 of pixel k: four channels of 6 bits each (stored as
// 4 b + 2: a change of one step, for example a dither of a GL driver,
// does not change b). 1 = nothing there.
fn depth_at(k: vec2<i32>) -> f32 {
    let t = textureLoad(g_depth, k, 0);
    let b = min(vec4<u32>(floor(t * (255.0 / 4.0))), vec4<u32>(63u));
    let u = b.x | (b.y << 6u) | (b.z << 12u) | (b.w << 18u);
    return f32(u) / 16777215.0;
}

fn normal_of(e: vec4<f32>) -> vec3<f32> {
    return normalize(e.xyz * 2.0 - vec3<f32>(1.0, 1.0, 1.0));
}

// 0..1 in a 4 x 4 pattern: the turn of the samples of each pixel. The blur
// (4 x 4) removes the pattern again.
fn bayer(p: vec2<i32>) -> f32 {
    var m = array<f32, 16>(0.0, 8.0, 2.0, 10.0, 12.0, 4.0, 14.0, 6.0,
                           3.0, 11.0, 1.0, 9.0, 15.0, 7.0, 13.0, 5.0);
    return (m[(p.y & 3) * 4 + (p.x & 3)] + 0.5) / 16.0;
}

// Ambient occlusion at the view-space point v with the normal n: the part
// of the sample points in the half space over n that a nearer surface
// hides (1 = open).
fn occlusion(p: vec2<i32>, v: vec3<f32>, n: vec3<f32>) -> f32 {
    let reach = g.fx.z;
    let a = select(vec3<f32>(1.0, 0.0, 0.0), vec3<f32>(0.0, 1.0, 0.0), abs(n.x) > 0.9);
    let t = normalize(cross(n, a));
    let b = cross(n, t);
    let turn = bayer(p) * 6.2831853;
    let shift = bayer(vec2<i32>(p.y + 1, p.x + 2));
    let s = vec2<f32>(frame_size());
    var hidden = 0.0;
    for (var i = 0; i < AO_SAMPLES; i = i + 1) {
        let u = (f32(i) + 0.5) / f32(AO_SAMPLES);
        let phi = f32(i) * 2.3999632 + turn;
        let r = sqrt(u);
        let dir = t * (r * cos(phi)) + b * (r * sin(phi)) + n * sqrt(max(1.0 - u, 0.0));
        let f = fract(f32(i) * 0.618034 + shift);
        let q = v + dir * (reach * mix(AO_NEAR, 1.0, f * f));
        let c = g.proj * vec4<f32>(q, 1.0);
        if (c.w <= 1e-20) {
            continue;
        }
        let uv = vec2<f32>(c.x / c.w * 0.5 + 0.5, 0.5 - c.y / c.w * 0.5);
        let k = vec2<i32>(floor(uv * s));
        if (!inside(k)) {
            continue;
        }
        let d = depth_at(k);
        if (d >= 1.0) {
            continue;
        }
        let w = view_at(k, d);
        // The surface there is nearer to the camera than the sample point
        // (view space looks along -z): it hides the point. Far surfaces
        // count less (range).
        let range = smoothstep(0.0, 1.0, reach / max(abs(v.z - w.z), 1e-20));
        hidden = hidden + select(0.0, range, w.z >= q.z + AO_BIAS * reach);
    }
    return 1.0 - hidden / f32(AO_SAMPLES);
}

// The normal of pixel k, or n when k is not on the surface of v (another
// layer behind or in front, or nothing).
fn side(k: vec2<i32>, v: vec3<f32>, n: vec3<f32>, tol: f32) -> vec3<f32> {
    if (!inside(k)) {
        return n;
    }
    let e = textureLoad(g_norm, k, 0);
    if (e.a < 0.5) {
        return n;
    }
    let w = view_at(k, depth_at(k));
    if (abs(dot(w - v, n)) > tol) {
        return n;
    }
    return normal_of(e);
}

// Cavity: the change of the normal across the pixel, in view space (as the
// screen-space cavity of Blender): > 0 on a convex edge, < 0 in a concave
// one. After the dead zone and the gain: -1..1.
fn cavity(p: vec2<i32>, v: vec3<f32>, n: vec3<f32>) -> f32 {
    let o = max(i32(round(g.fx.w)), 1);
    let tol = CAV_PLANE * f32(o) * pixel_size(v);
    let nl = side(p - vec2<i32>(o, 0), v, n, tol);
    let nr = side(p + vec2<i32>(o, 0), v, n, tol);
    let nu = side(p - vec2<i32>(0, o), v, n, tol);
    let nd = side(p + vec2<i32>(0, o), v, n, tol);
    let c = (nr.x - nl.x) + (nu.y - nd.y);
    return sign(c) * clamp((abs(c) - CAV_DEAD) * CAV_GAIN, 0.0, 1.0);
}

@fragment
fn fs_effects(i: FullOut) -> @location(0) vec4<f32> {
    let p = vec2<i32>(floor(i.pos.xy));
    let e = textureLoad(g_norm, p, 0);
    if (e.a < 0.5) {
        return vec4<f32>(1.0, 0.5, 0.0, 0.0);
    }
    let n = normal_of(e);
    let v = view_at(p, depth_at(p));
    var ao = 1.0;
    if (g.fx.x > 0.0 && g.fx.z > 0.0) {
        ao = occlusion(p, v, n);
    }
    var cav = 0.0;
    if (g.fx.y > 0.0) {
        cav = cavity(p, v, n);
    }
    return vec4<f32>(ao, 0.5 + 0.5 * cav, 0.0, 1.0);
}

// The smooth result: the occlusion is the mean of a 4 x 4 block (it
// removes the pattern of bayer), the cavity the mean of 3 x 3 (weights
// 1 2 1). Only pixels on the plane of the pixel count: the shade does not
// run over an edge to another surface.
@fragment
fn fs_blur(i: FullOut) -> @location(0) vec4<f32> {
    let p = vec2<i32>(floor(i.pos.xy));
    let e = textureLoad(g_norm, p, 0);
    if (e.a < 0.5) {
        return vec4<f32>(1.0, 0.5, 0.0, 0.0);
    }
    let n = normal_of(e);
    let v = view_at(p, depth_at(p));
    let px = pixel_size(v);
    var ao = 0.0;
    var aw = 0.0;
    var cv = 0.0;
    var cw = 0.0;
    for (var dy = -2; dy <= 2; dy = dy + 1) {
        for (var dx = -2; dx <= 2; dx = dx + 1) {
            let k = p + vec2<i32>(dx, dy);
            if (!inside(k)) {
                continue;
            }
            let f = textureLoad(g_norm, k, 0);
            if (f.a < 0.5) {
                continue;
            }
            let w = view_at(k, depth_at(k));
            let far = abs(dot(w - v, n))
                > BLUR_PLANE * px * (1.0 + f32(abs(dx) + abs(dy)));
            let r = textureLoad(g_raw, k, 0);
            // The 4 x 4 block: -2..1 (the 5th row and column are only for
            // the cavity).
            if (dx < 2 && dy < 2 && !far) {
                ao = ao + r.r;
                aw = aw + 1.0;
            }
            if (abs(dx) <= 1 && abs(dy) <= 1) {
                // The cavity is on the edges: no plane test, only the
                // other surfaces (a jump in depth) stay out.
                let jump = abs(w.z - v.z) > 8.0 * px * (1.0 + f32(abs(dx) + abs(dy)));
                let wt = f32((2 - abs(dx)) * (2 - abs(dy)));
                if (!jump) {
                    cv = cv + (r.g - 0.5) * wt;
                    cw = cw + wt;
                }
            }
        }
    }
    let a = select(1.0, ao / max(aw, 1.0), aw > 0.0);
    let c = select(0.0, cv / max(cw, 1.0), cw > 0.0);
    return vec4<f32>(a, 0.5 + c, 0.0, 1.0);
}
