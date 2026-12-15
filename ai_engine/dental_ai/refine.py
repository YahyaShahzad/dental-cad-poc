"""BoundaryRefiner (ARCHITECTURE §8, inside LabelPostprocessor): geometry-aware refinement of the transferred labels
on the ORIGINAL mesh. Algorithm and parameters: docs/SEGMENTATION_TRANSFER.md §4.

Energy (Potts MRF on the original face-adjacency graph, solved by alpha-beta swap graph cuts):
    E(L) = sum_i  a_i * -log P_i(L_i)  +  lam * sum_(i,j) w_ij [L_i != L_j]
    a_i  = face area / mean face area                 (resolution independent data term)
    w_ij = (edge length / mean edge length) * exp(-theta_ij / sigma)
           sigma = SIGMA_CONCAVE for concave edges (grooves, interproximal valleys, gingival crease: cheap to cut)
                   SIGMA_CONVEX  for convex edges (cusp ridges: expensive to cut)
P_i is the model's probability transferred to face i (closest simplified triangle).

Restrictions (brief §3): only faces in a band around existing label boundaries may change; a face may only take a
label that already occurs within its band neighbourhood (no new teeth, no jumps across a tooth); excluded faces are
fixed; geometry is never touched. Guards undo changes that would create a new disconnected piece of a tooth or move
more than MAX_CLASS_CHANGE of a tooth's area. Every operation is logged.
"""
from dataclasses import asdict, dataclass

import numpy as np
from scipy import sparse
from scipy.sparse.csgraph import breadth_first_order, connected_components, maximum_flow
from scipy.spatial import cKDTree

NC = 17
EPS = 1e-4


@dataclass(frozen=True)
class RefineParams:
    band_scale: float = 1.5        # band radius = band_scale * resolution (median simplified-mesh edge length):
                                   # the transfer can only be wrong on the scale of the simplified triangles
    lam: float = 1.0               # weight of the boundary (pairwise) term against the data term
    sigma_concave: float = 0.35    # rad; concave dihedral angles make the cut cheap
    sigma_convex: float = 1.5      # rad; convex edges keep most of their cost
    sweeps: int = 2                # alpha-beta swap passes over all adjacent label pairs
    max_class_change: float = 0.15 # undo a tooth's changes if they exceed this fraction of its area
    scale: int = 1000              # float -> integer capacities for scipy max-flow


def _band(centroids, labels, a, b, edge_mid, radius):
    """Faces whose centroid lies within `radius` of a label-change edge, and for each of them the labels found on
    the label-change edges within that radius (the only labels the face may take)."""
    n = len(labels)
    change = labels[a] != labels[b]
    band = np.zeros(n, bool)
    allowed = np.zeros((n, NC), bool)
    allowed[np.arange(n), labels] = True
    if not change.any():
        return band, allowed
    tree = cKDTree(edge_mid[change])
    d, _ = tree.query(centroids, distance_upper_bound=radius)
    band = np.isfinite(d)
    la, lb = labels[a[change]], labels[b[change]]
    ids = np.flatnonzero(band)
    for i, near in zip(ids, tree.query_ball_point(centroids[ids], radius)):
        allowed[i, la[near]] = True
        allowed[i, lb[near]] = True
    return band, allowed


def _swap(alpha, beta, labels, nodes_mask, D, a, b, w, scale):
    """One alpha-beta swap move (Boykov, Veksler & Zabih 2001). Returns the new labels of the swap nodes."""
    nodes = np.flatnonzero(nodes_mask)
    if len(nodes) == 0:
        return None
    idx = -np.ones(len(labels), np.int64)
    idx[nodes] = np.arange(len(nodes))
    m = len(nodes)
    S, T = m, m + 1
    cap_s = D[nodes, beta].copy()   # cut when node goes to the sink side = takes beta
    cap_t = D[nodes, alpha].copy()  # cut when node stays on the source side = takes alpha
    ia, ib = idx[a], idx[b]
    # edges to fixed neighbours (outside the move): Potts cost if the node's label differs from the neighbour's
    for u, v in ((ia, b), (ib, a)):
        sel = (u >= 0) & ~nodes_mask[v]
        lab = labels[v[sel]]
        np.add.at(cap_s, u[sel], w[sel] * (lab != beta))
        np.add.at(cap_t, u[sel], w[sel] * (lab != alpha))
    inner = (ia >= 0) & (ib >= 0)
    rows = np.r_[np.full(m, S), np.arange(m), ia[inner], ib[inner]]
    cols = np.r_[np.arange(m), np.full(m, T), ib[inner], ia[inner]]
    caps = np.r_[cap_s, cap_t, w[inner], w[inner]]
    caps = np.maximum(np.rint(caps * scale), 0).astype(np.int32)
    C = sparse.csr_matrix((caps, (rows, cols)), shape=(m + 2, m + 2))
    C.sum_duplicates()
    flow = maximum_flow(C, S, T).flow
    R = (C - flow).tocsr()
    R.data[R.data < 0] = 0
    R.eliminate_zeros()
    reach = breadth_first_order(R, S, directed=True, return_predecessors=False)
    source_side = np.zeros(m + 2, bool)
    source_side[reach] = True
    return np.where(source_side[:m], alpha, beta)


def _energy(labels, D, a, b, w, faces):
    return float(D[faces, labels[faces]].sum() + w[labels[a] != labels[b]].sum())


def refine(labels, P, adjacency, edge_length, angles, convex, area, fixed, centroids, edge_mid, resolution,
           params: RefineParams = RefineParams()):
    """Refine `labels` (per original face) using transferred probabilities P (n, 17).

    adjacency: (m, 2) face pairs sharing an edge; edge_length, angles (rad), convex, edge_mid (midpoints): per pair;
    area, centroids: per face; fixed: bool per face that must not change (excluded / outside inference);
    resolution: median edge length of the simplified mesh the model ran on (native units).
    Returns (new labels, log dict).
    """
    labels = np.asarray(labels).astype(np.int64)
    n = len(labels)
    a, b = adjacency[:, 0], adjacency[:, 1]
    log = {"method": "alpha_beta_swap_graph_cut", "params": asdict(params), "moves": [], "guards": []}
    if n == 0 or len(a) == 0:
        log.update(faces_changed=0)
        return labels.copy(), log

    mean_area = float(area[area > 0].mean()) if (area > 0).any() else 1.0
    mean_len = float(edge_length[edge_length > 0].mean()) if (edge_length > 0).any() else 1.0
    D = (area / mean_area)[:, None] * -np.log(np.clip(P, EPS, 1.0))
    sigma = np.where(convex, params.sigma_convex, params.sigma_concave)
    w = params.lam * (edge_length / mean_len) * np.exp(-angles / sigma)

    change = labels[a] != labels[b]
    radius = params.band_scale * float(resolution)
    band, allowed = _band(centroids, labels, a, b, edge_mid, radius)
    band &= ~fixed
    log["band_radius_native"] = round(radius, 5)

    out = labels.copy()
    faces = np.flatnonzero(band)
    log["band_faces"] = int(band.sum())
    log["energy_before"] = round(_energy(out, D, a, b, w, faces), 3)
    pairs = np.unique(np.sort(np.stack([labels[a[change]], labels[b[change]]], 1), axis=1), axis=0)
    for sweep in range(params.sweeps):
        moved = 0
        for alpha, beta in pairs:
            nodes = band & ((out == alpha) | (out == beta)) & allowed[:, alpha] & allowed[:, beta]
            new = _swap(int(alpha), int(beta), out, nodes, D, a, b, w, params.scale)
            if new is None:
                continue
            ids = np.flatnonzero(nodes)
            diff = int((out[ids] != new).sum())
            if diff:
                out[ids] = new
                moved += diff
                log["moves"].append({"sweep": sweep, "pair": [int(alpha), int(beta)], "faces": diff})
        if moved == 0:
            break
    log["energy_after_cut"] = round(_energy(out, D, a, b, w, faces), 3)

    # guard 1: a tooth must not gain a new disconnected piece (no islands, no merging through a gap)
    for c in np.unique(out):
        sel = out[a] == c
        sel &= out[b] == c
        mask = out == c
        ids = np.flatnonzero(mask)
        loc = -np.ones(n, np.int64)
        loc[ids] = np.arange(len(ids))
        G = sparse.coo_matrix((np.ones(sel.sum()), (loc[a[sel]], loc[b[sel]])), shape=(len(ids), len(ids)))
        _, comp = connected_components(G, directed=False)
        had = labels[ids] == c
        keep = np.unique(comp[had]) if had.any() else np.array([], int)
        lost = ids[~np.isin(comp, keep)]
        if len(lost):
            out[lost] = labels[lost]
            log["guards"].append({"guard": "new_disconnected_piece", "class": int(c), "faces_reverted": int(len(lost))})
    # guard 2: limit how much area any tooth gains or loses (narrow structures are never eroded away)
    for c in range(1, NC):
        before = area[labels == c].sum()
        if before <= 0:
            continue
        moved = (labels == c) != (out == c)
        frac = float(area[moved].sum() / before)
        if frac > params.max_class_change:
            out[moved] = labels[moved]
            log["guards"].append({"guard": "max_class_change", "class": int(c), "fraction": round(frac, 4),
                                  "faces_reverted": int(moved.sum())})
    assert not np.any(out[fixed] != labels[fixed])
    log["energy_after"] = round(_energy(out, D, a, b, w, faces), 3)
    log["faces_changed"] = int((out != labels).sum())
    gained = {int(c): int(((out == c) & (labels != c)).sum()) for c in range(NC)}
    lost = {int(c): int(((labels == c) & (out != c)).sum()) for c in range(NC)}
    log["per_class"] = {c: {"gained": gained[c], "lost": lost[c]} for c in range(NC) if gained[c] or lost[c]}
    return out, log
