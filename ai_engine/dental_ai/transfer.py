"""PredictionTransfer (ARCHITECTURE §8): carries the model's per-face prediction on the <=16k simplified mesh to the
faces of the ORIGINAL scan. Algorithms: docs/SEGMENTATION_TRANSFER.md.

Two correspondences:
- nearest_centroid(): the historical method (nearest simplified-face centroid). Kept as the baseline and for
  scripts/parity_check.py.
- closest_triangle(): exact closest point on the simplified SURFACE for each original face centroid. Returns the
  source triangle id and the Euclidean transfer distance (native scan units).

Nothing here changes mesh geometry or face order.
"""
import numpy as np
from scipy.spatial import cKDTree

NO_SOURCE = -1


def nearest_centroid(V16, F16, points):
    """Index of the nearest simplified-face centroid for each point (historical transfer)."""
    _, nn = cKDTree(V16[F16].mean(1)).query(points)
    return nn


def closest_point_on_triangles(p, a, b, c):
    """Closest point on triangle (a, b, c) to p, vectorised over rows (Ericson, Real-Time Collision Detection 5.1.5).
    Degenerate triangles fall back to their closest vertex or edge through the same region tests."""
    ab, ac, ap = b - a, c - a, p - a
    d1, d2 = np.einsum("ij,ij->i", ab, ap), np.einsum("ij,ij->i", ac, ap)
    bp = p - b
    d3, d4 = np.einsum("ij,ij->i", ab, bp), np.einsum("ij,ij->i", ac, bp)
    cp = p - c
    d5, d6 = np.einsum("ij,ij->i", ab, cp), np.einsum("ij,ij->i", ac, cp)
    va = d3 * d6 - d5 * d4
    vb = d5 * d2 - d1 * d6
    vc = d1 * d4 - d3 * d2
    out = np.empty_like(p)
    done = np.zeros(len(p), bool)

    def put(mask, value):
        m = mask & ~done
        out[m] = value[m] if np.ndim(value) == 2 else value
        done[m] = True

    with np.errstate(divide="ignore", invalid="ignore"):
        put((d1 <= 0) & (d2 <= 0), a)                                           # vertex a
        put((d3 >= 0) & (d4 <= d3), b)                                          # vertex b
        v = d1 / (d1 - d3)
        put((vc <= 0) & (d1 >= 0) & (d3 <= 0), a + v[:, None] * ab)             # edge ab
        put((d6 >= 0) & (d5 <= d6), c)                                          # vertex c
        w = d2 / (d2 - d6)
        put((vb <= 0) & (d2 >= 0) & (d6 <= 0), a + w[:, None] * ac)             # edge ac
        w = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        put((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0), b + w[:, None] * (c - b))  # edge bc
        denom = va + vb + vc
        v, w = vb / denom, vc / denom
        put(np.ones(len(p), bool), a + v[:, None] * ab + w[:, None] * ac)       # interior
    bad = ~np.isfinite(out).all(1)
    if bad.any():  # zero-area triangle whose region tests divided by zero: take the nearest vertex
        tri = np.stack([a[bad], b[bad], c[bad]], 1)
        k = np.linalg.norm(tri - p[bad, None], axis=2).argmin(1)
        out[bad] = tri[np.arange(bad.sum()), k]
    return out


def _triangle_samples(tris, spacing):
    """Barycentric grid samples on every triangle. Returns (points, owner triangle, covering bound h).

    A triangle with longest edge L is split n = ceil(L / spacing) times per edge; every point of it then lies within
    L / n <= spacing of one of its own samples (a point of a triangle is within the longest edge of each vertex)."""
    L = np.linalg.norm(tris - np.roll(tris, 1, axis=1), axis=2).max(1)
    n = np.maximum(np.ceil(L / spacing).astype(int), 1)
    pts, owner = [], []
    for m in np.unique(n):
        ids = np.flatnonzero(n == m)
        i, j = np.meshgrid(np.arange(m + 1), np.arange(m + 1), indexing="ij")
        keep = i + j <= m
        u, v = (i[keep] / m), (j[keep] / m)
        w = 1 - u - v
        t = tris[ids]
        pts.append((w[None, :, None] * t[:, None, 0] + u[None, :, None] * t[:, None, 1]
                    + v[None, :, None] * t[:, None, 2]).reshape(-1, 3))
        owner.append(np.repeat(ids, keep.sum()))
    h = float((L / n).max()) if len(L) else 0.0
    return np.vstack(pts), np.concatenate(owner), h


def closest_triangle(V16, F16, points, k: int = 12, chunk: int = 50_000):
    """Exact closest simplified triangle for each point.

    Triangles are covered by sample points no farther than h from any of their surface points. Candidates for a
    point are the triangles owning its k nearest samples; the best exact point-triangle distance among them is
    certified when it is <= d_k - h (every triangle outside the candidates has all samples beyond d_k, so it is at
    least d_k - h away). Uncertified points are retried with 4k samples until certified.
    Returns (triangle id, distance, closest point). Distances are in native scan units.
    """
    tris = V16[F16]
    edges = np.linalg.norm(tris - np.roll(tris, 1, axis=1), axis=2)
    spacing = max(float(np.median(edges)) / 4, 1e-9)
    samples, owner, h = _triangle_samples(tris, spacing)
    tree = cKDTree(samples)
    n = len(points)
    src = np.full(n, NO_SOURCE, np.int64)
    dist = np.full(n, np.inf)
    closest = np.zeros((n, 3))
    for lo in range(0, n, chunk):
        todo = np.arange(lo, min(lo + chunk, n))
        kk = min(k, len(samples))
        while len(todo):
            dk, ik = tree.query(points[todo], k=kk)
            dk, ik = dk.reshape(len(todo), -1), ik.reshape(len(todo), -1)
            cand = owner[ik]                                              # (m, kk) triangle ids, with repeats
            P = np.repeat(points[todo], kk, axis=0)
            T = tris[cand.ravel()]
            Q = closest_point_on_triangles(P, T[:, 0], T[:, 1], T[:, 2])
            d = np.linalg.norm(Q - P, axis=1).reshape(len(todo), kk)
            j = d.argmin(1)
            rows = np.arange(len(todo))
            src[todo], dist[todo] = cand[rows, j], d[rows, j]
            closest[todo] = Q.reshape(len(todo), kk, 3)[rows, j]
            certified = (kk >= len(samples)) | (dist[todo] <= dk[:, -1] - h)
            todo = todo[~certified]
            kk = min(kk * 4, len(samples))
    return src, dist, closest


def probability_margin(P):
    """Top-1 minus top-2 class probability per row (0 = tie, 1 = certain)."""
    top2 = np.partition(P, -2, axis=1)[:, -2:]
    return top2[:, 1] - top2[:, 0]


def compare(labels_a, labels_b, valid=None) -> dict:
    """Agreement statistics between two per-face label arrays (e.g. baseline vs new transfer)."""
    m = np.ones(len(labels_a), bool) if valid is None else valid
    diff = (labels_a != labels_b) & m
    return {"faces_compared": int(m.sum()), "faces_different": int(diff.sum()),
            "agreement": round(float(1 - diff.sum() / max(m.sum(), 1)), 6)}
