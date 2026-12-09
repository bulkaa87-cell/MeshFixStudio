"""The look of the model in the 3D view (View > Visual Style, Ambient
Occlusion, Cavity): the edges of the triangles, and the shade.

SHARED CODE: MeshFix Studio and OpenFOAM Studio both use it, through
foamview.viewport (Viewport.set_look, LookMenu). It was look.py of the
MeshFix Studio application.

The shade is a factor of the colour: ambient occlusion makes the places
that the light cannot easily reach darker (gaps, corners, holes), cavity
makes the concave edges darker and the convex edges lighter.

foamview draws the shade for each pixel of the screen (set_effects, the FX_
values): it does not depend on the triangles. VTK, an old foamview and an
adapter that cannot do it get a shade per vertex, computed from the mesh
once per mesh (a cache). That shade follows the triangles: on the long,
thin triangles of a CAD mesh it can look torn.
"""

from __future__ import annotations

import threading
from collections import OrderedDict

import numpy as np
import pyvista as pv

# (key, menu text, shortcut, tooltip) of the visual styles, in the order of
# the menu. The shortcuts are the same as in Autodesk Fusion.
STYLES = (
    ("shaded", "Shaded", "Ctrl+4", "The surfaces, without the edges"),
    ("shaded_hidden", "Shaded with Hidden Edges", "Ctrl+5",
     "The surfaces and the edges of the triangles; the edges behind the "
     "surfaces show faintly"),
    ("shaded_visible", "Shaded with Visible Edges Only", "Ctrl+6",
     "The surfaces and the edges of the triangles that you can see"),
    ("wireframe", "Wireframe", "Ctrl+7",
     "All the edges of the triangles, without the surfaces"),
    ("wireframe_hidden", "Wireframe with Hidden Edges", "Ctrl+8",
     "The edges that you can see, and faintly the edges behind them"),
    ("wireframe_visible", "Wireframe with Visible Edges Only", "Ctrl+9",
     "Only the edges that you can see, without the surfaces"),
)
STYLE_KEYS = tuple(s[0] for s in STYLES)
DEFAULT_STYLE = "shaded"

SHADE = "Shade"                 # the point array of the shade

# The shade for each pixel (foamview, set_effects): the amounts (0..1) and
# the reach of the occlusion as a part of the model diagonal.
FX_AO = 1.0
FX_CAVITY = 1.0
FX_REACH = 0.05

# The shade per vertex (VTK). Ambient occlusion: rays per vertex, and the
# reach as a part of the model diagonal (things farther away do not darken
# a vertex).
AO_RAYS = 32
AO_REACH = 0.15
AO_MIN = 0.2                    # the factor of a fully closed vertex
AO_POWER = 2.0                  # more contrast in the half-open places
AO_SMOOTH = 3                   # passes of smooth() over the occlusion
# For the shade, the view divides the triangles that are longer
# than this part of the diagonal (only the shown surface, not the model):
# the shade is per vertex, and a large flat face of a CAD mesh has its
# vertices only on its border. At most AO_MAX_TRIS triangles.
AO_EDGE = 0.012
AO_MAX_TRIS = 3_000_000
# Cavity: the factor per unit of the cavity value, and its limits.
CAVITY_GAIN = 2.5
CAVITY_RANGE = (0.55, 1.15)
CAVITY_DEAD = 0.05


def has_surface(style: str) -> bool:
    """True: the style shows the surfaces in colour."""
    return style.startswith("shaded")


def has_edges(style: str) -> bool:
    return style != "shaded"


def hides_lines(style: str) -> bool:
    """True: the surfaces hide the edges behind them."""
    return style != "wireframe"


def shows_hidden(style: str) -> bool:
    """True: the edges behind the surfaces show faintly."""
    return style in ("shaded_hidden", "wireframe_hidden")


def _faces(mesh) -> np.ndarray:
    """The triangles (M,3) of an all-triangle mesh."""
    f = np.asarray(mesh.faces)
    if not f.size:
        return np.zeros((0, 3), np.int64)
    if mesh.is_all_triangles:
        return f.reshape(-1, 4)[:, 1:]
    return np.asarray(mesh.triangulate().faces).reshape(-1, 4)[:, 1:]


def weld(points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(unique points, index of each point in them). The view mesh splits
    the vertices on the sharp edges (for the normals); the edges and the
    cavity need the vertices joined again."""
    if not len(points):
        return points, np.zeros(0, np.int64)
    uniq, inv = np.unique(np.ascontiguousarray(points), axis=0,
                          return_inverse=True)
    return uniq, inv.ravel()


def edges(mesh, body_key: str | None = None) -> pv.PolyData | None:
    """The edges of the triangles as lines, each edge once. With
    `body_key`, each line gets the body of its first triangle (cell data
    of the same name), so the lines can have the colours of the bodies."""
    if mesh is None or not mesh.n_cells:
        return None
    f = _faces(mesh)
    if not len(f):
        return None
    pts, inv = weld(np.asarray(mesh.points))
    fw = inv[f]
    e = np.concatenate([fw[:, [0, 1]], fw[:, [1, 2]], fw[:, [2, 0]]])
    e.sort(axis=1)
    keep = e[:, 0] != e[:, 1]
    key = e[:, 0].astype(np.int64) * (len(pts) + 1) + e[:, 1]
    key[~keep] = -1
    _u, first = np.unique(key, return_index=True)
    first = first[key[first] >= 0]
    lines = np.column_stack([np.full(len(first), 2), e[first]]).ravel()
    out = pv.PolyData(pts, lines=lines)
    if body_key and body_key in mesh.cell_data:
        ids = np.asarray(mesh.cell_data[body_key])
        if len(ids) == len(f):
            out.cell_data[body_key] = np.tile(ids, 3)[first]
    return out


def cavity(mesh) -> np.ndarray:
    """The cavity value of each point: > 0 in a concave place (a groove, an
    inner corner), < 0 on a convex edge. The mean of the slopes to the
    neighbours along the vertex normal. The value spreads over the
    triangles of the vertex: shaded_mesh divides the long triangles first."""
    f = _faces(mesh)
    n = mesh.n_points
    if not len(f) or not n:
        return np.zeros(n, np.float32)
    pts, inv = weld(np.asarray(mesh.points, float))
    fw = inv[f]
    # The normal of each joined vertex: the sum of the face normals around
    # it, weighted by the area. The view mesh has the face normals of the
    # view (each part turned outward): the winding of the file can be wrong.
    fn = np.cross(pts[fw[:, 1]] - pts[fw[:, 0]], pts[fw[:, 2]] - pts[fw[:, 0]])
    cn = mesh.cell_data.get("Normals")
    if cn is not None and len(cn) == len(f) and mesh.is_all_triangles:
        area = 0.5 * np.linalg.norm(fn, axis=1)
        fn = np.asarray(cn, float) * area[:, None]
    vn = np.zeros_like(pts)
    for k in range(3):
        np.add.at(vn, fw[:, k], fn)
    ln = np.linalg.norm(vn, axis=1)
    vn = vn / np.where(ln > 0, ln, 1.0)[:, None]
    a = np.concatenate([fw[:, 0], fw[:, 1], fw[:, 2], fw[:, 1], fw[:, 2], fw[:, 0]])
    b = np.concatenate([fw[:, 1], fw[:, 2], fw[:, 0], fw[:, 0], fw[:, 1], fw[:, 2]])
    d = pts[b] - pts[a]
    dl = np.linalg.norm(d, axis=1)
    ok = dl > 0
    a, b, d, dl = a[ok], b[ok], d[ok], dl[ok]
    slope = np.einsum("ij,ij->i", vn[a], d) / dl
    m = len(pts)
    cnt = np.bincount(a, minlength=m).astype(float)
    cnt[cnt == 0] = 1.0
    val = np.bincount(a, weights=slope, minlength=m) / cnt
    return val[inv].astype(np.float32)


def point_normals(mesh) -> np.ndarray:
    """The normal of each point for the rays of the ambient occlusion: the
    face normals of the view around the point, weighted by the area. (The
    point normals of the view can come from a merged point on a sharp edge:
    then they point into the solid.)"""
    f = _faces(mesh)
    p = np.asarray(mesh.points, float)
    fn = np.cross(p[f[:, 1]] - p[f[:, 0]], p[f[:, 2]] - p[f[:, 0]])
    cn = mesh.cell_data.get("Normals")
    if cn is not None and len(cn) == len(f) and mesh.is_all_triangles:
        fn = np.asarray(cn, float) * (0.5 * np.linalg.norm(fn, axis=1))[:, None]
    vn = np.zeros_like(p)
    for k in range(3):
        np.add.at(vn, f[:, k], fn)
    ln = np.linalg.norm(vn, axis=1)
    return (vn / np.where(ln > 0, ln, 1.0)[:, None]).astype(np.float32)


def smooth(mesh, values: np.ndarray, passes: int) -> np.ndarray:
    """Each value becomes the mean of itself and its neighbours (the
    vertices joined, see weld), `passes` times. The shade per vertex then
    has no saw teeth along the rows of triangles."""
    f = _faces(mesh)
    if not passes or not len(f):
        return values
    _pts, inv = weld(np.asarray(mesh.points))
    m = int(inv.max()) + 1
    fw = inv[f]
    a = np.concatenate([fw[:, 0], fw[:, 1], fw[:, 2]])
    b = np.concatenate([fw[:, 1], fw[:, 2], fw[:, 0]])
    a, b = np.concatenate([a, b]), np.concatenate([b, a])
    cnt = np.bincount(a, minlength=m).astype(float) + 1.0
    v = (np.bincount(inv, weights=values, minlength=m)
         / np.maximum(np.bincount(inv, minlength=m), 1))
    for _ in range(passes):
        v = (v + np.bincount(a, weights=v[b], minlength=m)) / cnt
    return v[inv].astype(np.float32)


def occlusion(mesh, normals: np.ndarray) -> np.ndarray | None:
    """Ambient occlusion of each point (1 = open, 0 = closed), or None when
    foamview has no `occlusion` (an old build)."""
    try:
        from . import _native
    except ImportError:
        return None
    fn = getattr(_native, "occlusion", None)
    f = _faces(mesh)
    if fn is None or not len(f):
        return None
    reach = AO_REACH * max(float(mesh.length), 1e-12)
    return np.asarray(fn(np.ascontiguousarray(mesh.points, np.float32),
                         np.ascontiguousarray(f, np.uint32),
                         np.ascontiguousarray(normals, np.float32),
                         float(reach), AO_RAYS))


class ShadeCache:
    """The shade of the last meshes, so a change of the style, the bodies
    shown or the section does not compute it again."""

    def __init__(self, size: int = 8):
        self.size = size
        self._data: OrderedDict = OrderedDict()
        # The view reads, a worker thread writes (Viewport._start_shade).
        self._lock = threading.Lock()

    @staticmethod
    def _key(mesh, what: str):
        p = np.ascontiguousarray(mesh.points)
        f = np.ascontiguousarray(mesh.faces)
        return (what, p.shape, f.shape, hash(p.tobytes()), hash(f.tobytes()))

    def peek(self, mesh, what: str):
        """The value, or KeyError when it is not computed."""
        key = self._key(mesh, what)
        with self._lock:
            val = self._data[key]
            self._data.move_to_end(key)
            return val

    def get(self, mesh, what: str, make):
        key = self._key(mesh, what)
        with self._lock:
            if key in self._data:
                self._data.move_to_end(key)
                return self._data[key]
        val = make()
        with self._lock:
            self._data[key] = val
            while len(self._data) > self.size:
                self._data.popitem(last=False)
        return val


def refine(mesh):
    """The surface with its long triangles divided (AO_EDGE), for the
    ambient occlusion. The point normals and the cell data stay."""
    if not mesh.is_all_triangles or not mesh.n_cells:
        return mesh
    diag = max(float(mesh.length), 1e-12)
    f = _faces(mesh)
    p = np.asarray(mesh.points)
    longest = max(float(np.linalg.norm(p[f[:, i]] - p[f[:, (i + 1) % 3]],
                                       axis=1).max()) for i in range(3))
    edge = AO_EDGE * diag
    if longest <= edge:
        return mesh
    out = mesh.subdivide_adaptive(max_edge_len=edge,
                                  max_n_tris=max(AO_MAX_TRIS, mesh.n_cells))
    nrm = out.point_data.get("Normals")
    if nrm is not None:
        n = np.asarray(nrm, np.float32)
        ln = np.linalg.norm(n, axis=1)
        out.point_data["Normals"] = n / np.where(ln > 0, ln, 1.0)[:, None]
    return out


def shaded_key(ao: bool, cav: bool) -> str:
    """The name of the shaded mesh in a ShadeCache."""
    return f"shaded ao={int(ao)} cavity={int(cav)}"


def shaded_mesh(mesh, ao: bool, cav: bool, cache: ShadeCache | None = None):
    """The mesh to show with the shade: a copy with the long triangles
    divided (refine), with the point array SHADE. `mesh` itself when there
    is no shade. Slow for a large mesh (seconds): Viewport calls it in
    a worker thread, and finds the result in the cache (shaded_key)."""
    if not (ao or cav) or mesh is None or not mesh.n_points:
        return mesh
    if cache is not None:
        return cache.get(mesh, shaded_key(ao, cav),
                         lambda: _shaded_mesh(mesh, ao, cav, cache))
    return _shaded_mesh(mesh, ao, cav, None)


def _shaded_mesh(mesh, ao: bool, cav: bool, cache: ShadeCache | None):
    get = (cache.get if cache is not None
           else lambda _m, _w, make: make())
    shown = get(mesh, "refined", lambda: refine(mesh))
    k = shade(shown, ao, cav, cache)
    if k is None:
        return mesh
    shown = shown.copy(deep=False)
    shown.point_data[SHADE] = k
    return shown


def shade(mesh, ao: bool, cav: bool, cache: ShadeCache | None = None
          ) -> np.ndarray | None:
    """The factor of the colour of each point, or None (no shade)."""
    if not (ao or cav) or mesh is None or not mesh.n_points:
        return None
    get = (cache.get if cache is not None
           else lambda _m, _w, make: make())
    k = np.ones(mesh.n_points, np.float32)
    if ao:
        def make():
            a = occlusion(mesh, point_normals(mesh))
            return None if a is None else smooth(mesh, a, AO_SMOOTH)

        a = get(mesh, "ao", make)
        if a is not None:
            k *= AO_MIN + (1.0 - AO_MIN) * np.clip(a, 0.0, 1.0) ** AO_POWER
    if cav:
        c = get(mesh, "cavity", lambda: cavity(mesh))
        # A dead zone: the facets of a smooth curved surface give small
        # values, and without it the triangles show as a faint grid.
        c = np.sign(c) * np.maximum(np.abs(c) - CAVITY_DEAD, 0.0)
        k *= np.clip(1.0 - CAVITY_GAIN * c, *CAVITY_RANGE)
    return k
