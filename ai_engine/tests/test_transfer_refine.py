"""Phase 2-3 tests: original-face identity through base removal, closest-triangle transfer, excluded faces,
boundary refinement (docs/SEGMENTATION_TRANSFER.md). Synthetic meshes only; no checkpoint needed."""
import os
import sys

import numpy as np
import pytest
import trimesh

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dental_ai import transfer  # noqa: E402
from dental_ai.fdi import NUM_CLASSES  # noqa: E402
from dental_ai.preprocess import remove_base, remove_base_tracked  # noqa: E402
from dental_ai.refine import RefineParams, refine  # noqa: E402


# ------------------------------------------------------------------ helpers

def legacy_remove_base(V, F, force=None):
    """The pre-2026-12-15 implementation, verbatim, as the geometry reference."""
    mm = trimesh.Trimesh(V, F, process=False)
    _, ev = np.linalg.eigh(np.cov(V.T)); ax = ev[:, 0]
    h = V @ ax; n = mm.face_normals @ ax; fc = h[F].mean(1); best = None
    for end in (h.min(), h.max()):
        mask = (np.abs(n) > 0.95) & (np.abs(fc - end) < 1.0)
        area = mm.area_faces[mask].sum()
        if best is None or area > best[0]: best = (area, mask)
    ratio = float(best[0] / mm.area_faces.sum())
    if force is False or (force is None and ratio < 0.10):
        return V, F
    mm.update_faces(~best[1]); mm.remove_unreferenced_vertices()
    parts = mm.split(only_watertight=False); mm = max(parts, key=lambda p: len(p.faces))
    return np.asarray(mm.vertices, float), np.asarray(mm.faces)


def model_block(subdivisions=3, with_island=True, shuffle=0):
    """A dental-model-like block: bumpy top (teeth), flat bottom (base), optional small loose island."""
    m = trimesh.creation.box(extents=(40.0, 30.0, 6.0))
    for _ in range(subdivisions):
        m = m.subdivide()
    V = np.asarray(m.vertices, float).copy()
    top = V[:, 2] > 2.9
    V[top, 2] += 1.5 * np.sin(V[top, 0] / 3.0) ** 2
    F = np.asarray(m.faces)
    if with_island:
        isl = trimesh.creation.icosphere(1, radius=0.8)
        F = np.vstack([F, np.asarray(isl.faces) + len(V)])
        V = np.vstack([V, np.asarray(isl.vertices) + [0, 0, 8.0]])
    if shuffle:
        order = np.random.default_rng(shuffle).permutation(len(F))
        F = F[order]
    return V, F


def strip(nx=121, ny=12, groove=True):
    """Height-field strip x in [-3, 3]; a concave groove at x = 0 is the true boundary between two teeth."""
    xs, ys = np.linspace(-3, 3, nx), np.linspace(0, 1.2, ny)
    X, Y = np.meshgrid(xs, ys, indexing="ij")
    Z = -1.0 * np.exp(-(X ** 2) / 0.08) if groove else np.zeros_like(X)
    V = np.stack([X.ravel(), Y.ravel(), Z.ravel()], 1)
    idx = np.arange(nx * ny).reshape(nx, ny)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel(), idx[:-1, 1:].ravel()
    F = np.vstack([np.stack([a, b, c], 1), np.stack([a, c, d], 1)])
    return V, F


def run_refine(V, F, labels, P, fixed=None, resolution=0.4, params=RefineParams()):
    m = trimesh.Trimesh(V, F, process=False)
    e = m.face_adjacency_edges
    fixed = np.zeros(len(F), bool) if fixed is None else fixed
    return refine(labels, P, m.face_adjacency, np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1),
                  m.face_adjacency_angles, m.face_adjacency_convex, m.area_faces, fixed, V[F].mean(1),
                  V[e].mean(1), resolution, params)


def boundary_x(V, F, labels, la, lb):
    m = trimesh.Trimesh(V, F, process=False)
    a = m.face_adjacency
    sel = ((labels[a[:, 0]] == la) & (labels[a[:, 1]] == lb)) | ((labels[a[:, 0]] == lb) & (labels[a[:, 1]] == la))
    e = m.face_adjacency_edges[sel]
    return V[e].mean(1)[:, 0]


# ------------------------------------------------------------------ base removal / identity

@pytest.mark.parametrize("shuffle", [0, 7])
def test_base_removal_geometry_unchanged_and_identity_exact(shuffle):
    V, F = model_block(shuffle=shuffle)
    Vn, Fn, info, kept = remove_base_tracked(V, F)
    Vl, Fl = legacy_remove_base(V, F)
    assert info["applied"]
    np.testing.assert_array_equal(Vn, Vl)          # model input identical to the historical code (parity)
    np.testing.assert_array_equal(Fn, Fl)
    traced = kept >= 0
    np.testing.assert_array_equal(Vn[Fn[traced]], V[F[kept[traced]]])   # every kept face maps to its original
    assert len(np.unique(kept[traced])) == traced.sum()
    # the base (flat bottom) and the loose island are excluded; nothing on the bumpy top is
    excluded = np.ones(len(F), bool); excluded[kept[traced]] = False
    centroids = V[F].mean(1)
    assert excluded[centroids[:, 2] < -2.99].all()
    assert excluded[centroids[:, 2] > 7.0].all()
    assert not excluded[(centroids[:, 2] > 3.0) & (centroids[:, 2] < 6.0)].any()
    assert info["faces_removed"] == int(excluded.sum())
    # the 3-tuple API is unchanged
    Vr, Fr, _ = remove_base(V, F)
    np.testing.assert_array_equal(Fr, Fn)


def test_identity_does_not_confuse_coincident_faces():
    """A loose duplicate of a kept triangle (same centroid, separate vertices) is removed with its component. The old
    centroid match would call it kept; index tracking must not."""
    V, F = model_block(with_island=False)
    top = np.flatnonzero(V[F].mean(1)[:, 2] > 3.0)[0]
    dup_v = V[F[top]].copy()
    V2 = np.vstack([V, dup_v])
    F2 = np.vstack([F, [[len(V), len(V) + 1, len(V) + 2]]])
    _, _, info, kept = remove_base_tracked(V2, F2)
    assert len(F2) - 1 not in set(kept.tolist())
    assert top in set(kept.tolist())
    # the legacy centroid test would have kept it
    d = np.linalg.norm(V2[F2].mean(1)[-1] - V[F[top]].mean(0))
    assert d < 1e-9


def test_no_base_keeps_every_face_in_order():
    V, F = strip()
    Vn, Fn, info, kept = remove_base_tracked(V, F, force=False)
    assert not info["applied"]
    np.testing.assert_array_equal(kept, np.arange(len(F)))


# ------------------------------------------------------------------ closest-triangle transfer

def test_closest_triangle_is_exact_against_brute_force():
    rng = np.random.default_rng(1)
    m = trimesh.creation.icosphere(3)
    V = np.asarray(m.vertices) + rng.normal(0, 0.02, m.vertices.shape)
    F = np.asarray(m.faces).copy()
    F[0] = [F[0, 0], F[0, 0], F[0, 1]]              # a degenerate (zero-area) triangle must not break anything
    pts = rng.normal(0, 0.7, (800, 3))
    src, dist, q = transfer.closest_triangle(V, F, pts)
    tris = V[F]
    best = np.full(len(pts), np.inf)
    for t in tris:
        Q = transfer.closest_point_on_triangles(pts, *(np.repeat(t[None, i], len(pts), 0) for i in range(3)))
        best = np.minimum(best, np.linalg.norm(Q - pts, axis=1))
    np.testing.assert_allclose(dist, best, atol=1e-12)
    np.testing.assert_allclose(np.linalg.norm(q - pts, axis=1), dist, atol=1e-12)


def test_closest_triangle_beats_nearest_centroid_at_a_boundary():
    """A point on a large triangle, next to its edge with small triangles: the nearest centroid is a small triangle
    across the boundary, the closest surface triangle is the large one that contains the point."""
    V = np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0],            # big triangle 0 (tooth A)
                  [10, 0, 0], [0, 10, 0], [5.5, 5.5, 0],        # small triangles across the hypotenuse (tooth B)
                  [10, 0, 0], [5.5, 5.5, 0], [10.5, 0.5, 0]], float)
    F = np.arange(9).reshape(3, 3)
    p = np.array([[4.6, 4.6, 0.0]])
    nn = transfer.nearest_centroid(V, F, p)
    src, dist, _ = transfer.closest_triangle(V, F, p)
    assert nn[0] != 0 and src[0] == 0 and dist[0] < 1e-12


def test_probability_margin_and_compare():
    P = np.array([[0.7, 0.2, 0.1], [0.4, 0.4, 0.2], [1.0, 0.0, 0.0]])
    np.testing.assert_allclose(transfer.probability_margin(P), [0.5, 0.0, 1.0])
    c = transfer.compare(np.array([1, 2, 3]), np.array([1, 0, 3]))
    assert c == {"faces_compared": 3, "faces_different": 1, "agreement": round(2 / 3, 6)}


# ------------------------------------------------------------------ refinement

def strip_case(offset=0.2, conf=0.51):
    V, F = strip()
    cx = V[F].mean(1)[:, 0]
    labels = np.where(cx < offset, 7, 10)            # transferred boundary misplaced by `offset` from the groove
    P = np.full((len(F), NUM_CLASSES), (1 - conf) / (NUM_CLASSES - 1))
    near = np.abs(cx - offset) < 1.2
    P[np.arange(len(F)), labels] = np.where(near, conf, 0.95)
    P[np.arange(len(F)), np.where(labels == 7, 10, 7)] = np.where(near, 1 - conf - 0.01, 0.01)
    P /= P.sum(1, keepdims=True)
    return V, F, labels, P


def test_refinement_moves_boundary_to_the_concave_groove():
    V, F, labels, P = strip_case()
    out, log = run_refine(V, F, labels, P)
    before = np.abs(boundary_x(V, F, labels, 7, 10)).mean()
    after = np.abs(boundary_x(V, F, out, 7, 10)).mean()
    assert after < 0.25 * before and after < 0.05
    assert log["faces_changed"] > 0 and log["energy_after"] <= log["energy_before"]
    assert set(np.unique(out)) <= set(np.unique(labels))   # no new labels


def test_refinement_without_geometry_cue_keeps_confident_boundary():
    V, F = strip(groove=False)
    cx = V[F].mean(1)[:, 0]
    labels = np.where(cx < 0.6, 7, 10)
    P = np.full((len(F), NUM_CLASSES), 0.001)
    P[np.arange(len(F)), labels] = 0.98
    out, log = run_refine(V, F, labels, P)
    assert log["faces_changed"] == 0


def test_refinement_never_touches_fixed_faces_and_keeps_narrow_structures():
    V, F, labels, P = strip_case()
    cx = V[F].mean(1)[:, 0]
    narrow = (cx > 1.0) & (cx < 1.06)                 # a 2-face-wide confident structure of another class
    labels = labels.copy(); labels[narrow] = 3
    P = P.copy(); P[narrow] = 0.001; P[narrow, 3] = 0.98
    fixed = cx < -2.0
    labels[fixed] = 0
    out, _ = run_refine(V, F, labels, P, fixed)
    np.testing.assert_array_equal(out[fixed], labels[fixed])
    assert (out[narrow] == 3).all()


def test_refinement_guard_reverts_new_disconnected_pieces():
    V, F, labels, P = strip_case()
    cx = V[F].mean(1)[:, 0]
    # model strongly prefers tooth 7 on an isolated patch inside tooth 10, away from the boundary band
    patch = (cx > 1.0) & (cx < 1.3)
    P = P.copy(); P[patch] = 0.001; P[patch, 7] = 0.99
    out, log = run_refine(V, F, labels, P, resolution=1.0)
    adj = trimesh.Trimesh(V, F, process=False).face_adjacency
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    for c in (7, 10):
        ids = np.flatnonzero(out == c)
        loc = -np.ones(len(out), int); loc[ids] = np.arange(len(ids))
        s = (out[adj[:, 0]] == c) & (out[adj[:, 1]] == c)
        n, _ = connected_components(coo_matrix((np.ones(s.sum()), (loc[adj[s, 0]], loc[adj[s, 1]])),
                                               shape=(len(ids), len(ids))), directed=False)
        assert n == 1


# ------------------------------------------------------------------ whole pipeline with a stand-in model

class FakeModel:
    """Geometric stand-in for DilatedToothSegNet (no checkpoint): x < 0 is tooth class 7, x >= 0 class 10, the
    lower part of the block is gum. Probabilities depend on the input coordinates only."""
    version, seed, mode = "fake", 0, "reference"

    def __init__(self):
        self.forward_passes = 0
        self.on_pass = None

    def segment(self, V, F):
        self.forward_passes += 1
        c = V[F].mean(1)
        # recover the un-rotated frame: the stand-in only needs a deterministic answer per orientation
        P = np.full((len(F), NUM_CLASSES), 0.01)
        P[:, 7] += (c[:, 0] < 0) * 0.9
        P[:, 10] += (c[:, 0] >= 0) * 0.9
        return P / P.sum(1, keepdims=True)


def test_pipeline_excluded_faces_are_gum_in_every_variant():
    from dental_ai.io import Scan
    from dental_ai.pipeline import Options, run_segmentation
    V, F = model_block(subdivisions=4)
    res = run_segmentation(Scan(V=V, F=F), "upper", FakeModel(), Options(force_orientation=0, min_faces=0))
    s = res.summary
    assert s["base_removal"]["applied"] and "base_removal" in s["steps_applied"]
    ex = res.excluded
    assert ex.any() and (~ex).any()
    for arr in (res.labels, res.labels_raw, res.labels_clean):
        assert (arr[ex] == 0).all()
    assert (res.transfer_src[ex] == transfer.NO_SOURCE).all() and np.isnan(res.transfer_dist[ex]).all()
    assert (res.transfer_src[~ex] >= 0).all() and np.isfinite(res.transfer_dist[~ex]).all()
    assert (res.confidence[ex] == 0).all() and (res.margin[ex] == 0).all()
    assert res.probs16.shape[1] == NUM_CLASSES
    assert s["transfer"]["method"] == "closest_triangle" and s["transfer"]["excluded_faces"] == int(ex.sum())
    assert "boundary_refinement" in s["steps_applied"] and s["refinement"]["method"] == "alpha_beta_swap_graph_cut"
    # the historical baseline is still produced for comparison and parity
    assert res.labels_baseline.shape == res.labels.shape
    # original geometry and face order are untouched
    assert res.labels.shape == (len(F),)


def test_pipeline_historical_mode_matches_baseline_without_base():
    from dental_ai.io import Scan
    from dental_ai.pipeline import Options, run_segmentation
    V, F = model_block(subdivisions=4, with_island=False)
    opts = Options(force_orientation=0, remove_base=False, transfer="nearest_centroid", refine=False)
    res = run_segmentation(Scan(V=V, F=F), "upper", FakeModel(), opts)
    np.testing.assert_array_equal(res.labels, res.labels_baseline)
    np.testing.assert_array_equal(res.labels_clean, res.labels_baseline)
