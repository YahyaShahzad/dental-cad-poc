"""MarginDetector (class diagram): detect() = RidgeDetector (stage 1) + MarginSplineFitter (stage 2); refit() for
user edits. Needs a prepared tooth for a meaningful result (C-20)."""
import numpy as np

from ..common import Arch, long_axis, occlusal_axis, quality, result, unavailable
from . import ridge as ridge_mod
from . import spline


FALLBACK = "gum_line"   # when detection fails: propose the gum line as an editable starting margin ("none" = fail)
GUM_MAX_HEIGHT = 0.5    # ignore gum-line vertices above this fraction of the tooth height (from the cervical end):
                        # small gum-labelled islands on the occlusal surface of a prep otherwise pull the margin up [A]


def cervical_gum_ids(arch: Arch, fdi: int, gum_vertex_ids, axis) -> np.ndarray:
    """Gum-line vertices in the cervical part of the tooth only (see GUM_MAX_HEIGHT)."""
    ids = np.unique(np.asarray(gum_vertex_ids))
    tooth, _ = arch.submesh(arch.faces_of(fdi))
    h = tooth.vertices @ axis
    keep = arch.V[ids] @ axis <= h.min() + GUM_MAX_HEIGHT * (h.max() - h.min())
    return ids[keep] if keep.sum() >= 8 else ids


def _from_gum_line(arch, fdi, gum_ids, rg, axis, inputs, params) -> dict:
    """Starting margin for the technician to edit: one gum-line point per 5 degree sector, spline-fitted.
    Always low confidence; the reason says detection failed."""
    P = arch.V[np.unique(gum_ids)]
    u = np.cross(axis, [1.0, 0, 0] if abs(axis[0]) < 0.9 else [0, 1.0, 0])
    u /= np.linalg.norm(u)
    w = np.cross(axis, u)
    q = P - rg.centre
    ang = np.arctan2(q @ w, q @ u) % (2 * np.pi)
    sector = np.minimum((ang / (2 * np.pi) * ridge_mod.SECTORS).astype(int), ridge_mod.SECTORS - 1)
    pts = np.array([P[sector == k].mean(0) for k in range(ridge_mod.SECTORS) if (sector == k).any()])
    ordr = np.argsort(np.arctan2((pts - rg.centre) @ w, (pts - rg.centre) @ u))
    values = spline.build_margin(pts[ordr], rg.region, axis, reference=P)
    values.update(fdi=fdi, coverage=round(rg.coverage, 3), curvature_contrast=round(rg.contrast, 2),
                  axis=np.round(axis, 5).tolist(), edited_by_user=False, ridge=rg.stats, source="gum_line",
                  candidates=np.round(P, 3).tolist())
    reason = (f"margin not found by curvature detection (coverage {rg.coverage:.0%}, need "
              f"{ridge_mod.MIN_COVERAGE:.0%}); starting curve placed on the gum line for the technician to edit")
    params = params | {"fallback": FALLBACK}
    return result("low_confidence", values, reason, inputs=inputs, parameters=params)


GROOVE = True           # no visible finish-line edge: estimate the margin at the tooth-gum groove floor (2026-12-15)


def _from_groove(arch, fdi, gv, rg, axis, inputs, params) -> dict:
    """Margin at the groove floor (ridge.detect_groove): an estimate, never 'measured'; the reason says why."""
    values = spline.build_margin(gv.points, gv.region, axis, reference=gv.all_candidates)
    edge_cov = 0.0 if rg is None else rg.coverage
    edge_txt = (f"edge found in {edge_cov:.0%} of the outline" if rg is None or rg.contrast >= ridge_mod.MIN_CONTRAST
                else f"no clear edge, curvature contrast {rg.contrast:.2f}")
    values.update(fdi=fdi, coverage=round(gv.coverage, 3), curvature_contrast=round(gv.contrast, 2),
                  axis=np.round(axis, 5).tolist(), edited_by_user=False, ridge=gv.stats, source="groove_floor",
                  edge_coverage=round(edge_cov, 3), candidates=np.round(gv.all_candidates, 3).tolist())
    reason = (f"no finish-line edge visible above the gum ({edge_txt}); margin "
              f"estimated at the floor of the tooth-gum groove (clear groove in {gv.coverage:.0%} of the outline). "
              "Check it and edit if the finish line is elsewhere")
    status = "estimated" if gv.coverage >= ridge_mod.LOW_COVERAGE else "low_confidence"
    issues = quality(arch, fdi)
    if values["checks"]["self_intersection"]:
        issues.append("margin curve self-intersects")
        status = "low_confidence"
    if issues:
        reason += "; " + "; ".join(issues)
    return result(status, values, reason, inputs=inputs, parameters=params | {"groove": {
        "lateral_in_mm": ridge_mod.GROOVE_LATERAL_IN_MM, "lateral_out_mm": ridge_mod.GROOVE_LATERAL_OUT_MM,
        "down_mm": ridge_mod.GROOVE_DOWN_MM, "up_mm": ridge_mod.GROOVE_UP_MM,
        "max_jump_mm": ridge_mod.GROOVE_MAX_JUMP_MM, "min_concavity": ridge_mod.GROOVE_MIN_CONCAVITY,
        "min_coverage": ridge_mod.GROOVE_MIN_COVERAGE}})


def parameters() -> dict:
    return {"band_mm": ridge_mod.BAND_MM, "max_from_gumline_mm": ridge_mod.MAX_FROM_GUMLINE_MM,
            "curvature_percentile": ridge_mod.PERCENTILE, "min_cluster_mm": ridge_mod.MIN_CLUSTER_MM,
            "sectors": ridge_mod.SECTORS, "min_coverage": ridge_mod.MIN_COVERAGE,
            "fit_tolerance_mm": spline.FIT_TOLERANCE_MM, "control_points": spline.N_CONTROL,
            "sample_step_mm": spline.SAMPLE_STEP_MM, "gum_max_height": GUM_MAX_HEIGHT,
            "target_mean_deviation_mm": spline.TARGET_MEAN_DEVIATION_MM}


def detect(arch: Arch, fdi: int, gum_vertex_ids, axis=None, inputs: dict | None = None):
    """Returns (result dict, Ridge | None). axis: provisional insertion axis (default: tooth long axis)."""
    params = parameters()
    if not arch.present(fdi):
        return unavailable(f"tooth {fdi} was not segmented", inputs=inputs, parameters=params), None
    if gum_vertex_ids is None or len(gum_vertex_ids) == 0:
        return unavailable("margin not found: no gum line for this tooth", inputs=inputs, parameters=params), None
    faces = arch.faces_of(fdi)
    tooth, _ = arch.submesh(faces)
    axis = np.asarray(axis, float) if axis is not None else long_axis(tooth, occlusal_axis(arch))
    gum_vertex_ids = cervical_gum_ids(arch, fdi, gum_vertex_ids, axis)
    rg = ridge_mod.detect(faces, arch.V, arch.F, arch.labels, np.asarray(gum_vertex_ids), axis)
    no_edge = rg is None or rg.coverage < ridge_mod.MIN_COVERAGE or rg.contrast < ridge_mod.MIN_CONTRAST
    if no_edge and GROOVE:   # no clear finish-line edge: a clear groove floor is the better estimate
        gv = ridge_mod.detect_groove(faces, arch.V, arch.F, arch.labels, np.asarray(gum_vertex_ids), axis)
        if gv is not None and gv.coverage >= ridge_mod.GROOVE_MIN_COVERAGE:
            return _from_groove(arch, fdi, gv, rg, axis, inputs, params), gv
    if (rg is None or rg.coverage < ridge_mod.MIN_COVERAGE) and FALLBACK == "gum_line" and rg is not None:
        return _from_gum_line(arch, fdi, np.asarray(gum_vertex_ids), rg, axis, inputs, params), rg
    if rg is None or rg.coverage < ridge_mod.MIN_COVERAGE:
        cov = 0.0 if rg is None else rg.coverage
        r = unavailable(f"margin not found (candidate coverage {cov:.0%}, need {ridge_mod.MIN_COVERAGE:.0%})",
                        inputs=inputs, parameters=params)
        if rg is not None:
            r["values"] = {"coverage": round(cov, 3), "ridge": rg.stats}
        return r, rg
    values = spline.build_margin(rg.points, rg.region, axis, reference=rg.all_candidates)
    issues = quality(arch, fdi)
    if rg.coverage < ridge_mod.LOW_COVERAGE:
        issues.append(f"candidate coverage {rg.coverage:.0%} (< {ridge_mod.LOW_COVERAGE:.0%})")
    if rg.contrast < ridge_mod.MIN_CONTRAST:
        issues.append(f"low curvature contrast ({rg.contrast:.2f}); the tooth may not be prepared")
    if values["checks"]["self_intersection"]:
        issues.append("margin curve self-intersects")
    if not values["checks"]["mean_deviation_within_target"]:
        issues.append(f"mean deviation above {spline.TARGET_MEAN_DEVIATION_MM} mm")
    values.update(fdi=fdi, coverage=round(rg.coverage, 3), curvature_contrast=round(rg.contrast, 2),
                  axis=np.round(axis, 5).tolist(), edited_by_user=False, ridge=rg.stats, source="curvature",
                  candidates=np.round(rg.all_candidates, 3).tolist())
    return result("measured" if not issues else "low_confidence", values, "; ".join(issues) or None,
                  inputs=inputs, parameters=params), rg


def refit(control_points, region, axis, reference, inputs: dict | None = None) -> dict:
    """User edit: interpolate the edited control points, snap, validate. Status 'estimated' (ANALYSIS_METHODS §2.7)."""
    values = spline.build_margin(np.asarray(control_points, float), region, np.asarray(axis, float),
                                 reference=np.asarray(reference, float), interpolate=True)
    issues = []
    if values["checks"]["self_intersection"]:
        issues.append("edited margin self-intersects")
    if not values["checks"]["within_surface_tolerance"]:
        issues.append("parts of the edited margin are off the surface")
    values.update(edited_by_user=True, axis=np.round(axis, 5).tolist(),
                  note="Deviation is measured from the automatically detected candidates to the edited curve.")
    return result("estimated", values, "; ".join(issues) or "edited by the user", inputs=inputs,
                  parameters=parameters())


class MarginDetector:
    """MarginDetector «control» of the class diagram: detect (ridge detection + spline, gum-line / groove
    fallbacks) and refit after a user edit. Internally RidgeDetector (ridge.py) + MarginSplineFitter (spline.py)."""
    detect = staticmethod(detect)
    refit = staticmethod(refit)
    parameters = staticmethod(parameters)
