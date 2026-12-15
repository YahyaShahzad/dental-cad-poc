"""PipelineWorker-facing segmentation pipeline: notebook cell 141 as one function, epoch 35 only.

Steps and defaults follow DATA_PIPELINE.md section 4 (approved 2026-12-09): base removal automatic,
connected-component clean-up on, MIN_FACES = 100 on; LOW / SMOOTH / SPLIT_INCISORS / SWAP off.
Raw labels are kept next to the cleaned ones and every applied step is recorded.

2026-12-15 (docs/SEGMENTATION_TRANSFER.md, approved): original-face identity is tracked by index through base
removal; excluded faces are set to gum (0) in every label variant; labels reach the original mesh through the
closest simplified triangle (with probabilities, source triangle, distance and margin); boundary refinement on the
original mesh is on by default. The historical nearest-centroid labels are still computed (labels_baseline) for
comparison and scripts/parity_check.py.
"""
import time
from dataclasses import dataclass, field

import numpy as np
import trimesh
from . import orientation, transfer
from .extraction import tooth_table
from .fdi import NUM_CLASSES, class_to_fdi, fdi_to_class
from .io import Scan, faces_hash
from .postprocess import postprocess, smooth_labels, smooth_probs, split_pair
from .preprocess import remove_base_tracked, simplify16k
from .refine import RefineParams, refine
from .segmentation import DilatedToothSegNet


@dataclass
class Options:
    remove_base: bool | None = None   # None = automatic (notebook default)
    force_orientation: int | None = None
    orientation_search: str = "full"   # "full" (notebook, 61 passes) or "early_stop" (DECISIONS 2026-12-10)
    postprocess: bool = True
    min_faces: int = 100
    low: float = 0.0
    smooth: bool = False
    split_incisors: bool = False
    swap: tuple | None = None
    transfer: str = "closest_triangle"   # or "nearest_centroid" (historical correspondence)
    refine: bool = True                  # BoundaryRefiner on the original mesh (approved default 2026-12-15)


@dataclass
class SegResult:
    labels: np.ndarray        # uint8 per ORIGINAL face, after the recorded clean-up (+ refinement when applied)
    labels_raw: np.ndarray    # uint8 per ORIGINAL face, argmax transferred, no clean-up
    confidence: np.ndarray    # float32 per ORIGINAL face (max softmax on the 16k mesh, transferred; 0 if excluded)
    excluded: np.ndarray      # bool per ORIGINAL face: not part of the inference input (base removal)
    teeth: list
    summary: dict = field(default_factory=dict)
    lab16_raw: np.ndarray = None
    lab16: np.ndarray = None
    conf16: np.ndarray = None
    labels_clean: np.ndarray = None       # uint8 per original face: clean-up steps without refinement
    labels_baseline: np.ndarray = None    # uint8: historical nearest-centroid transfer + clean-up (parity, comparison)
    confidence_baseline: np.ndarray = None
    probs16: np.ndarray = None            # (n16, 17) float32 model probabilities on the simplified mesh
    transfer_src: np.ndarray = None       # int64 per original face: source simplified triangle (-1 = excluded)
    transfer_dist: np.ndarray = None      # float32 per original face: distance to that triangle (native units; NaN)
    margin: np.ndarray = None             # float32 per original face: top-1 minus top-2 probability (0 if excluded)
    refinement: dict = None               # BoundaryRefiner log


def run_segmentation(scan: Scan, jaw: str, model: DilatedToothSegNet, opts: Options = Options()) -> SegResult:
    t0 = time.time()
    passes0 = model.forward_passes
    V, F = scan.V, scan.F
    steps = []
    # base removal (input geometry only; the original mesh is kept for transfer and export)
    if opts.remove_base is not False:
        Vi, Fi, base, kept = remove_base_tracked(V, F, force=opts.remove_base)
    else:
        Vi, Fi, base, kept = V, F, {"applied": False, "forced": False}, np.arange(len(F))
    if base["applied"]:
        steps.append("base_removal")
    # original faces that were part of the inference input, by index (not by geometric matching)
    excluded = np.ones(len(F), bool)
    excluded[kept[kept >= 0]] = False
    V16, F16 = simplify16k(Vi, Fi)
    C16 = V16 - V16.mean(0)
    P = None
    if opts.orientation_search == "early_stop" and opts.force_orientation is None:
        M, orient, P = orientation.search_early_stop(model.segment, C16, F16)
    elif opts.orientation_search in ("full", "early_stop"):
        M, orient = orientation.search(model.segment, C16, F16, force=opts.force_orientation)
    else:
        raise ValueError(f"ORIENTATION_SEARCH must be full or early_stop, got {opts.orientation_search!r}")

    adj = trimesh.Trimesh(V16, F16, process=False).face_adjacency
    if P is None:
        P = model.segment(C16 @ M, F16)
    if opts.smooth:
        P = smooth_probs(P, adj); steps.append("smooth_probs")
    lab16, conf16 = P.argmax(1), P.max(1)
    if opts.low > 0:
        lab16 = np.where(conf16 < opts.low, 0, lab16); steps.append(f"low<{opts.low}")
    raw16 = lab16.copy()
    if opts.split_incisors:
        lab16 = split_pair(lab16, V16[F16].mean(1), 8, 9, 7, 10); steps.append("split_incisors")
    if opts.postprocess:
        lab16 = postprocess(lab16, adj); steps.append("connected_component_cleanup")

    C = V[F].mean(1)

    def finish(fl, conf_like=None):
        """Steps after transfer that every variant shares (recorded once in `steps`)."""
        fl = fl.copy()
        if opts.smooth:
            fl = smooth_labels(fl, mesh().face_adjacency)
        if opts.min_faces:
            small = [c for c in range(1, NUM_CLASSES) if 0 < (fl == c).sum() < opts.min_faces]
            for c in small: fl[fl == c] = 0
        if opts.swap:
            x, y = fdi_to_class(opts.swap[0], jaw), fdi_to_class(opts.swap[1], jaw)
            fl = np.where(fl == x, y, np.where(fl == y, x, fl))
        return fl

    _mesh = []

    def mesh():
        if not _mesh:
            _mesh.append(trimesh.Trimesh(V, F, process=False))
        return _mesh[0]

    # historical baseline: nearest simplified-face centroid, no excluded handling (kept for parity / comparison)
    nn = transfer.nearest_centroid(V16, F16, C)
    fl_base = finish(lab16[nn])
    conf_base = conf16[nn]

    # transfer to every inference face of the ORIGINAL scan
    if opts.transfer == "closest_triangle":
        src, dist, _ = transfer.closest_triangle(V16, F16, C)
    elif opts.transfer == "nearest_centroid":
        src = nn.copy()
        dist = np.linalg.norm(C - V16[F16].mean(1)[nn], axis=1)
    else:
        raise ValueError(f"transfer must be closest_triangle or nearest_centroid, got {opts.transfer!r}")
    src[excluded] = transfer.NO_SOURCE
    dist = dist.astype(np.float32)
    dist[excluded] = np.nan
    valid = ~excluded
    Pt = np.zeros((len(F), NUM_CLASSES), np.float32)
    Pt[valid] = P[src[valid]]
    Pt[excluded, 0] = 1.0                       # excluded = background, never a tooth
    margin = np.zeros(len(F), np.float32)
    margin[valid] = transfer.probability_margin(P)[src[valid]]
    conf = np.zeros(len(F), np.float32)
    conf[valid] = conf16[src[valid]]
    fl_raw = np.zeros(len(F), np.int64)
    fl_raw[valid] = raw16[src[valid]]
    fl0 = np.zeros(len(F), np.int64)
    fl0[valid] = lab16[src[valid]]
    if opts.transfer != "nearest_centroid" or base["applied"]:
        steps.append(f"transfer_{opts.transfer}" + ("_excluded_to_gum" if base["applied"] else ""))

    refinement = None
    fl_ref = fl0
    if opts.refine:
        m = mesh()
        adj = m.face_adjacency
        e = m.face_adjacency_edges
        e16 = V16[F16]
        resolution = float(np.median(np.linalg.norm(e16 - np.roll(e16, 1, axis=1), axis=2)))
        fl_ref, refinement = refine(fl0, Pt, adj, np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1),
                                    m.face_adjacency_angles, m.face_adjacency_convex, m.area_faces, excluded,
                                    C, V[e].mean(1), resolution, RefineParams())
        steps.append("boundary_refinement")
    if opts.smooth:
        steps.append("smooth_labels")
    if opts.min_faces:
        steps.append(f"min_faces<{opts.min_faces}")
    if opts.swap:
        steps.append(f"swap{tuple(opts.swap)}")
    fl_clean = finish(fl0)
    fl = finish(fl_ref)
    for arr in (fl_clean, fl):
        arr[excluded] = 0

    teeth = tooth_table(V, F, fl, conf, jaw)
    summary = {
        "model_version": model.version, "seed": model.seed,
        "segmentation_mode": getattr(model, "mode", "reference"), "jaw": jaw,
        "original_faces": int(len(F)), "faces_sha256": faces_hash(F),
        "simplified_faces": int(len(F16)), "base_removal": base, "orientation": orient,
        "options": {k: getattr(opts, k) for k in Options.__dataclass_fields__},
        "steps_applied": steps,
        "transfer": {
            "method": opts.transfer, "points": "original face centroids", "excluded_faces": int(excluded.sum()),
            "distance_native": ({f"p{q}": round(float(np.nanpercentile(dist, q)), 5) for q in (50, 95, 99, 100)}
                                if valid.any() else None),
            "low_margin_faces": int((margin[valid] < 0.2).sum()),
            "vs_nearest_centroid": {"raw": transfer.compare(raw16[nn], fl_raw, valid),
                                    "final": transfer.compare(fl_base, fl, valid)},
        },
        "refinement": refinement,
        "teeth_raw_16k": {class_to_fdi(c, jaw): int((raw16 == c).sum()) for c in range(1, NUM_CLASSES) if (raw16 == c).any()},
        "forward_passes": model.forward_passes - passes0, "seconds": round(time.time() - t0, 1),
    }
    return SegResult(labels=fl.astype(np.uint8), labels_raw=fl_raw.astype(np.uint8), confidence=conf.astype(np.float32),
                     excluded=excluded, teeth=teeth, summary=summary, lab16_raw=raw16, lab16=lab16, conf16=conf16,
                     labels_clean=fl_clean.astype(np.uint8), labels_baseline=fl_base.astype(np.uint8),
                     confidence_baseline=conf_base.astype(np.float32), probs16=P.astype(np.float32),
                     transfer_src=src, transfer_dist=dist, margin=margin, refinement=refinement)
