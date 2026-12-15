"""Visible tooth measurements on the original per-face-labelled scan."""
from dataclasses import asdict, dataclass
from math import isfinite
from typing import Literal

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from ..fdi import NUM_CLASSES, neighbours
from .common import MIN_MEAN_CONFIDENCE, Arch, chain_edges, face_graph
from .gumline import boundary_edges

ALGORITHM_VERSION = "dental_ai.anatomical_dimensions/1.0.0"
AXES = {"mesiodistal": "distal_to_mesial", "buccolingual": "lingual_to_buccal", "occlusogingival": "gingival_to_occlusal"}
AXIS_WARNINGS = {
    "mesiodistal": {"missing_neighbours", "unreliable_mesiodistal_direction"},
    "buccolingual": {"missing_neighbours", "unreliable_mesiodistal_direction", "unreliable_buccal_direction"},
    "occlusogingival": {"unreliable_occlusal_direction", "occlusal_sign_from_normals"},
}


@dataclass(frozen=True)
class UnitEvidence:
    status: Literal["unconfirmed", "declared", "verified"] = "unconfirmed"
    millimetres_per_native_unit: float | None = None
    source: str | None = None

    def __post_init__(self):
        scale = self.millimetres_per_native_unit
        if self.status == "unconfirmed" and scale is None:
            return
        if (self.status not in {"declared", "verified"} or not self.source or not self.source.strip()
                or scale is None or isinstance(scale, (bool, np.bool_)) or not isfinite(scale) or scale <= 0):
            raise ValueError("physical units require declared or verified evidence, a positive scale and a source")
        object.__setattr__(self, "millimetres_per_native_unit", float(scale))


def _parts(arch: Arch, ids: np.ndarray) -> list[np.ndarray]:
    """Reuse the face graph, including shared edges of degree >2 when present."""
    mesh, _ = arch.submesh(ids)
    edges = mesh.edges_unique_inverse
    if np.any(np.bincount(edges) > 2):
        order = np.argsort(edges, kind="stable")
        same_edge = np.diff(edges[order]) == 0
        left, right = order[:-1][same_edge] // 3, order[1:][same_edge] // 3
        graph = coo_matrix((np.ones(len(left)), (left, right)), shape=(len(ids), len(ids))).tocsr()
    else:
        graph = face_graph(mesh)
    _, groups = connected_components(graph, directed=False)
    areas = np.bincount(groups, weights=arch.mesh.area_faces[ids])
    members = np.split(ids[np.argsort(groups, kind="stable")], np.cumsum(np.bincount(groups))[:-1])
    return [members[i] for i in np.argsort(-areas, kind="stable")]


def _centroid(arch: Arch, ids: np.ndarray) -> np.ndarray:
    return np.average(arch.mesh.triangles_center[ids], weights=arch.mesh.area_faces[ids], axis=0)


def _rough_boundary(points: np.ndarray, closed: bool) -> bool:
    segments = np.diff(np.vstack((points, points[:1])) if closed else points, axis=0)
    left = segments if closed else segments[:-1]
    right = np.roll(segments, -1, axis=0) if closed else segments[1:]
    lengths = np.linalg.norm(left, axis=1) * np.linalg.norm(right, axis=1)
    # Repeated turns sharper than 120 degrees are a scale-free zigzag heuristic.
    sharp = np.count_nonzero(np.einsum("ij,ij->i", left, right) < -0.5 * lengths)
    return sharp >= 4 and sharp >= 0.15 * len(lengths)


def _rim(arch: Arch, ids: np.ndarray, face_edges: np.ndarray, degrees: np.ndarray):
    edges, counts = np.unique(face_edges[ids], return_counts=True)
    rim_ids = edges[counts == 1]
    rim = arch.mesh.edges_unique[rim_ids]
    chains = chain_edges(rim)
    valences = np.unique(rim, return_counts=True)[1]
    warnings = {}
    if np.any(degrees[rim_ids] == 1):
        warnings["incomplete_geometry"] = "The tooth reaches an open edge of the original scan. Visible geometry may be incomplete."
    if np.any(degrees[edges] > 2) or np.any(valences != 2) or len(chains) > 1:
        warnings["irregular_boundary"] = "The region has a nonmanifold edge, open boundary chain or extra boundary loop."
    if any(_rough_boundary(arch.V[vertices], closed) for vertices, closed in chains):
        warnings["ragged_boundary"] = "The label rim contains repeated sharp reversals."
    return rim, warnings


def _plane_normal(points: np.ndarray) -> np.ndarray | None:
    if len(points) < 3:
        return None
    _, s, axes = np.linalg.svd(points - points.mean(axis=0), full_matrices=False)
    if s[0] <= 0 or s[1] < 0.10 * s[0] or s[2] > 0.35 * s[1]:
        return None
    return axes[-1]


def _frame(arch: Arch, fdi: int, centers: dict[int, np.ndarray], main: np.ndarray, gum: np.ndarray):
    center = centers[arch.cls(fdi)]
    points = np.asarray(list(centers.values()))
    nearby = neighbours(fdi)
    support = {side: centers.get(arch.cls(code)) if code is not None else None for side, code in nearby.items()}
    missing = [code for side, code in nearby.items() if code is not None and support[side] is None]
    warnings = {}
    if missing:
        warnings["missing_neighbours"] = "Missing immediate FDI neighbours: " + ", ".join(map(str, missing)) + "."
    axes = {name: {"name": name, "direction": None, "orientation": None} for name in AXES}
    normal = _plane_normal(points)
    source = "arch_tooth_centroids"
    if normal is None:
        normal = _plane_normal(np.unique(gum.reshape(-1, 3), axis=0))
        source = "cervical_boundary"
        warnings["unreliable_arch_plane"] = "Tooth centroids do not define a reliable arch plane."
    if normal is None:
        return axes, None, warnings

    # Orient the plane toward the crown from its labelled gum boundary. Open
    # surface normals are secondary evidence when no clear cervical sign exists.
    area = arch.mesh.area_faces[main]
    if len(gum):
        lengths = np.linalg.norm(gum[:, 1] - gum[:, 0], axis=1)
        midpoints = gum.mean(axis=1)
        offset = center - np.average(midpoints, weights=lengths, axis=0)
        facing = float(offset @ normal)
        if abs(facing) < 0.10 * np.linalg.norm(offset):
            facing = 0.0
    else:
        facing = 0.0
    if facing == 0:
        normal_vote = float(np.average(arch.mesh.face_normals[main] @ normal, weights=area))
        if abs(normal_vote) >= 0.10:
            facing = normal_vote
            warnings["occlusal_sign_from_normals"] = "Crown-side direction uses area-weighted surface normals."
    if facing:
        normal = normal if facing > 0 else -normal
        axes["occlusogingival"].update(direction=normal.tolist(), orientation=AXES["occlusogingival"])
    else:
        warnings["unreliable_occlusal_direction"] = "The arch plane is unsigned because the crown side could not be established."

    if all(point is None for point in support.values()):
        warnings["unreliable_mesiodistal_direction"] = "There is no usable immediate neighbour to establish the arch tangent."
        return axes, source, warnings
    tangent = ((support["mesial"] if support["mesial"] is not None else center)
               - (support["distal"] if support["distal"] is not None else center))
    md = tangent - (tangent @ normal) * normal
    length = np.linalg.norm(md)
    if length <= 0.10 * np.linalg.norm(tangent):
        warnings["unreliable_mesiodistal_direction"] = "The neighbouring centroids do not establish an in-plane tangent."
        return axes, source, warnings
    md /= length
    axes["mesiodistal"].update(direction=md.tolist(), orientation=AXES["mesiodistal"])

    bl = np.cross(normal, md)
    bl /= np.linalg.norm(bl)
    # Choose the outward sign using the arch interior, independently of jaw and scan pose.
    radial = center - points.mean(axis=0)
    spread = np.ptp((points - center) @ bl)
    transverse = float(radial @ bl)
    orientation = AXES["buccolingual"]
    if abs(transverse) <= 0.10 * max(spread, length):
        orientation = "unsigned"
        warnings["unreliable_buccal_direction"] = "The arch interior does not establish the buccal sign. The transverse span is sign-independent."
    elif transverse < 0:
        bl = -bl
    axes["buccolingual"].update(direction=bl.tolist(), orientation=orientation)
    return axes, source, warnings


def _segment(center, axis, lo, hi):
    return {"start": (center + lo * axis).tolist(), "end": (center + hi * axis).tolist()}


def _width(vertices, center, axis):
    offsets = (vertices - center) @ axis
    a, b = int(offsets.argmin()), int(offsets.argmax())
    return (float(offsets[b] - offsets[a]), _segment(center, axis, offsets[a], offsets[b]),
            {"start": vertices[a].tolist(), "end": vertices[b].tolist()})


def _height(vertices, center, axis, gum):
    lengths = np.linalg.norm(gum[:, 1] - gum[:, 0], axis=1)
    cervical = (gum.mean(axis=1) - center) @ axis
    order = np.argsort(cervical)
    median = cervical[order[np.searchsorted(np.cumsum(lengths[order]), lengths.sum() / 2)]]
    offsets = (vertices - center) @ axis
    top = int(offsets.argmax())
    if median >= 0 or offsets[top] <= median:
        return None
    return (float(offsets[top] - median), _segment(center, axis, median, offsets[top]),
            {"end": vertices[top].tolist()})


def measure(arch: Arch, fdi: int | None, *, scan_id: str, segmentation_run_id: str,
            label_variant: Literal["raw", "clean"], units: UnitEvidence = UnitEvidence()) -> dict:
    """Measure one permanent FDI tooth. Positions and directions use native scanner coordinates."""
    if label_variant not in ("raw", "clean") or not scan_id or not segmentation_run_id:
        raise ValueError("a scan ID, segmentation run ID and raw or clean label variant are required")
    if (arch.labels.shape != (len(arch.F),) or arch.labels.dtype.kind not in "iu"
            or np.any((arch.labels < 0) | (arch.labels >= NUM_CLASSES))):
        raise ValueError("expected one original dental class label per scan face")
    if arch.confidence is not None and arch.confidence.shape != arch.labels.shape:
        raise ValueError("segmentation confidence must have one value per original face")

    target = int(fdi) if isinstance(fdi, (int, np.integer)) and not isinstance(fdi, bool) else None
    identity = {"target_fdi": target, "scan_id": str(scan_id), "segmentation_run_id": str(segmentation_run_id),
                "label_variant": label_variant, "algorithm_version": ALGORITHM_VERSION}
    out = {**identity, "jaw": arch.jaw, "units": asdict(units), "coordinate_space": "original_scan_native",
           "axis_reference": None, "components": [], "regions": {}}
    scale = units.millimetres_per_native_unit
    length_unit = "native_unit" if scale is None else "mm"
    factor = 1.0 if scale is None else scale
    unit_warning = ({"units_unconfirmed": "Physical units are unconfirmed. Values are in native scan units."}
                    if scale is None else {})

    def metric(name, value, unit, warnings, *, mode="measured", axis=None, endpoints=None):
        status = "unavailable" if value is None else "low_confidence" if warnings else mode
        return {**identity, "metric": name, "value": value, "unit": unit, "axis": axis, "endpoints": endpoints,
                "quality_status": status, "warning_reason": " ".join(warnings.values()) or None,
                "warning_codes": list(warnings)}

    issue = {}
    try:
        cls = arch.cls(target)
    except ValueError:
        issue = {"invalid_target": "Select a valid permanent FDI tooth on this scan's jaw."}
    else:
        ids = np.flatnonzero(arch.labels == cls)
        if not len(ids):
            issue = {"missing_target": "The selected FDI tooth was not labelled on this scan."}
        else:
            areas = arch.mesh.area_faces
            valid = np.isfinite(areas) & (areas > 0)
            if not np.any(valid[ids]):
                issue = {"empty_surface": "The labelled region has no finite, nonzero-area triangles."}

    axes = {name: {"name": name, "direction": None, "orientation": None} for name in AXES}
    frame_warnings, base_warnings, cervical_warnings = {}, {}, {}
    if not issue:
        parts = _parts(arch, ids[valid[ids]])
        main = parts[0]
        centers = {cls: _centroid(arch, main)}
        for c in np.unique(arch.labels[valid]):
            if c not in (0, cls):
                centers[int(c)] = _centroid(arch, _parts(arch, np.flatnonzero((arch.labels == c) & valid))[0])
        center = centers[cls]
        face_edges = arch.mesh.edges_unique_inverse.reshape(-1, 3)
        degrees = np.bincount(face_edges.ravel())
        main_rim, main_warnings = _rim(arch, main, face_edges, degrees)
        main_edges = {tuple(sorted(edge)) for edge in main_rim}
        gum_edges, _ = boundary_edges(arch, target)
        gum = arch.V[gum_edges[[tuple(sorted(edge)) in main_edges for edge in gum_edges]]]
        rim_length = np.linalg.norm(arch.V[main_rim[:, 1]] - arch.V[main_rim[:, 0]], axis=1).sum()
        gum_length = np.linalg.norm(gum[:, 1] - gum[:, 0], axis=1).sum()
        if len(gum) and gum_length < 0.25 * rim_length:
            cervical_warnings["limited_cervical_boundary"] = "Less than a quarter of the dominant component's rim borders gum."
        axes, out["axis_reference"], frame_warnings = _frame(arch, target, centers, main, gum)
        if not valid[ids].all():
            base_warnings["degenerate_faces"] = "Invalid or zero-area triangles were excluded from measurement."
        if len(parts) > 1:
            base_warnings["disconnected_fragments"] = f"The target label has {len(parts)} edge-connected components."
        total_area = float(areas[ids[valid[ids]]].sum())
        for part in parts:
            area = float(areas[part].sum())
            out["components"].append({"face_count": len(part), "surface_area": area * factor**2,
                                      "unit": length_unit + "^2", "area_fraction": area / total_area,
                                      "centroid_native": _centroid(arch, part).tolist()})
        full_warnings = main_warnings.copy()
        for part in parts[1:]:
            _, part_warnings = _rim(arch, part, face_edges, degrees)
            full_warnings.update(part_warnings)
        regions = {"full_region": (ids[valid[ids]], len(parts), full_warnings),
                   "largest_component": (main, 1, main_warnings)}
    else:
        regions = dict.fromkeys(("full_region", "largest_component"), (None, None, issue))

    for scope, (rows, count, topology) in regions.items():
        warnings = {**base_warnings, **topology}
        if rows is not None:
            points = arch.V[np.unique(arch.F[rows])]
            area = float(areas[rows].sum()) * factor**2
            centroid = _centroid(arch, rows)
            conf = arch.confidence[rows] if arch.confidence is not None else None
            if conf is None or not np.isfinite(conf).all():
                warnings["confidence_unavailable"] = "Per-face segmentation confidence is unavailable for this region."
            elif conf.mean() < MIN_MEAN_CONFIDENCE:
                warnings["low_segmentation_confidence"] = "Mean segmentation confidence is below the existing analysis threshold."
        else:
            area = centroid = None
        physical = {**warnings, **unit_warning}
        m = {"tooth_surface_area": metric("tooth_surface_area", area, length_unit + "^2", physical),
             "surface_centroid": metric("surface_centroid", (centroid * factor).tolist() if centroid is not None else None,
                                        length_unit, physical),
             "connected_component_count": metric("connected_component_count", count, "count", issue)}
        m["surface_centroid"]["native_point"] = centroid.tolist() if centroid is not None else None

        for name, axis in axes.items():
            related = {code: reason for code, reason in frame_warnings.items()
                       if code == "unreliable_arch_plane" or code in AXIS_WARNINGS[name]}
            direction = axis["direction"]
            axis_warnings = {**warnings, **related}
            m[name + "_axis"] = metric(name + "_axis", direction, "unit_vector", axis_warnings,
                                       mode="estimated", axis=axis)
            name_metric = "visible_crown_height" if name == "occlusogingival" else name + "_width"
            measure_warnings = {**axis_warnings, **unit_warning}
            span = None
            if direction is not None and name != "occlusogingival":
                span = _width(points, center, np.asarray(direction))
            if name == "occlusogingival" and not issue:
                if direction is not None and len(np.unique(gum.reshape(-1, 3), axis=0)) >= 3:
                    span = _height(points, center, np.asarray(direction), gum)
                if span is None:
                    measure_warnings["cervical_reference_unavailable"] = "A signed crown axis and a usable cervical gum boundary are required."
                measure_warnings.update(cervical_warnings)
            value, endpoints, supports = span if span is not None else (None, None, None)
            m[name_metric] = metric(name_metric, value * factor if value is not None else None, length_unit,
                                    measure_warnings, mode="estimated", axis=axis, endpoints=endpoints)
            m[name_metric]["surface_support"] = supports
        out["regions"][scope] = m
    return out
