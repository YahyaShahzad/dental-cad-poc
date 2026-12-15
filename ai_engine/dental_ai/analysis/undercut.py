"""UndercutAnalyzer (ANALYSIS_METHODS §5): shadow test along a direction, depth below the height of contour."""
import numpy as np
import trimesh
from scipy.spatial import cKDTree

from .common import RayCaster, chain_edges, polyline_length, r3, result

OFFSET_MM = 0.01
GRID_MM = 0.02


def shadowed_faces(m: trimesh.Trimesh, d: np.ndarray, rc: RayCaster | None = None) -> np.ndarray:
    """Faces whose centroid ray along +d hits the same mesh (= undercut for path d)."""
    rc = rc or RayCaster(m)
    o = m.triangles_center + m.face_normals * OFFSET_MM
    return rc.hits(o, np.broadcast_to(d, o.shape).copy())


def undercut_area(m: trimesh.Trimesh, d: np.ndarray, rc: RayCaster | None = None) -> float:
    return float(m.area_faces[shadowed_faces(m, d, rc)].sum())


def _frame(d):
    u = np.cross(d, [1.0, 0, 0] if abs(d[0]) < 0.9 else [0, 1.0, 0])
    u /= np.linalg.norm(u)
    return u, np.cross(d, u)


def depth_field(m: trimesh.Trimesh, d: np.ndarray, under_faces: np.ndarray) -> np.ndarray:
    """Per-vertex depth (mm): horizontal distance from an undercut vertex's projection to the outline of the
    projected non-undercut surface. 0 for vertices not in undercut."""
    u, w = _frame(d)
    P2 = np.c_[m.vertices @ u, m.vertices @ w]
    under_v = np.zeros(len(m.vertices), bool)
    under_v[np.unique(m.faces[under_faces].ravel())] = True
    depth = np.zeros(len(m.vertices))
    if not under_faces.any() or under_faces.all():
        return depth
    lo = P2.min(0) - 2 * GRID_MM
    shape = np.ceil((P2.max(0) + 2 * GRID_MM - lo) / GRID_MM).astype(int) + 1
    mask = np.zeros(shape, bool)
    T = (P2[m.faces[~under_faces]] - lo) / GRID_MM          # triangles in grid units
    for t in T:
        x0, y0 = np.floor(t.min(0)).astype(int)
        x1, y1 = np.ceil(t.max(0)).astype(int)
        gx, gy = np.mgrid[x0:x1 + 1, y0:y1 + 1]
        p = np.c_[gx.ravel(), gy.ravel()].astype(float)
        a, b, c = t
        v0, v1, v2 = c - a, b - a, p - a
        den = v0[0] * v1[1] - v1[0] * v0[1]
        if abs(den) < 1e-12:
            continue
        s1 = (v2[:, 0] * v1[1] - v1[0] * v2[:, 1]) / den
        s2 = (v0[0] * v2[:, 1] - v2[:, 0] * v0[1]) / den
        inside = (s1 >= -0.05) & (s2 >= -0.05) & (s1 + s2 <= 1.05)
        mask[gx.ravel()[inside], gy.ravel()[inside]] = True
    edge = mask & ~(np.roll(mask, 1, 0) & np.roll(mask, -1, 0) & np.roll(mask, 1, 1) & np.roll(mask, -1, 1))
    bpts = np.argwhere(edge) * GRID_MM + lo
    if len(bpts) == 0:
        return depth
    vid = np.flatnonzero(under_v)
    q = P2[vid]
    gi = np.clip(np.round((q - lo) / GRID_MM).astype(int), 0, np.array(shape) - 1)
    hidden = mask[gi[:, 0], gi[:, 1]]
    dist, _ = cKDTree(bpts).query(q)
    depth[vid] = np.where(hidden, dist, 0.0)
    return depth


def analyse(m: trimesh.Trimesh, vertex_ids: np.ndarray, d, inputs: dict | None = None,
            status_on_scan: str = "estimated", source: str = "insertion") -> dict:
    """m: region mesh (target tooth); vertex_ids: original vertex id of each region vertex; d: path direction."""
    d = np.asarray(d, float)
    d = d / np.linalg.norm(d)
    under = shadowed_faces(m, d)
    depth = depth_field(m, d, under)
    a = m.face_adjacency
    sel = under[a[:, 0]] != under[a[:, 1]]
    chains = chain_edges(m.face_adjacency_edges[sel])
    survey = [{"points": r3(m.vertices[ids]), "closed": bool(c),
               "length_mm": round(polyline_length(m.vertices[ids], c), 2)} for ids, c in chains[:5]]
    nz = depth > 0
    values = {"direction": np.round(d, 5).tolist(), "direction_source": source,
              "area_mm2": round(float(m.area_faces[under].sum()), 3),
              "max_depth_mm": round(float(depth.max()), 3) if nz.any() else 0.0,
              "undercut_faces": int(under.sum()), "region_faces": int(len(m.faces)),
              "depth_field": {"vertex_ids": vertex_ids[nz].tolist(), "depth_mm": np.round(depth[nz], 3).tolist()},
              "survey_line": survey}
    return result(status_on_scan, values,
                  "geometric estimate on an open scan surface" if status_on_scan == "estimated" else None,
                  inputs=inputs, parameters={"ray_offset_mm": OFFSET_MM, "grid_mm": GRID_MM,
                                             "ray_backend": RayCaster(m).backend})


class UndercutAnalyzer:
    """UndercutAnalyzer «control» of the class diagram: detect (undercut map for a path of insertion, POC) and
    blockOut (fill undercuts on the die before crown design, not part of the POC)."""
    detect = staticmethod(analyse)

    @staticmethod
    def block_out(region, mask):
        from ..not_in_poc import not_in_poc
        not_in_poc("Undercut block-out (crown design)")
