"""InsertionDirectionFinder (ANALYSIS_METHODS §4): direction of least undercut near the occlusal axis."""
import numpy as np
import trimesh
from scipy.optimize import minimize

from .common import RayCaster, result
from .undercut import undercut_area

MAX_ANGLE_DEG = 30.0
N_SAMPLES = 500
LAMBDA = 0.01      # mm^2 per degree [A]
TOP_K = 5


def _fibonacci_cap(axis: np.ndarray, n: int, max_deg: float) -> np.ndarray:
    u = np.cross(axis, [1.0, 0, 0] if abs(axis[0]) < 0.9 else [0, 1.0, 0])
    u /= np.linalg.norm(u)
    w = np.cross(axis, u)
    i = np.arange(n) + 0.5
    cmin = np.cos(np.radians(max_deg))
    z = 1 - i / n * (1 - cmin)
    r = np.sqrt(1 - z ** 2)
    phi = i * np.pi * (3 - np.sqrt(5))
    return (z[:, None] * axis + (r * np.cos(phi))[:, None] * u + (r * np.sin(phi))[:, None] * w)


def _angle(a, b) -> float:
    return float(np.degrees(np.arccos(np.clip(a @ b / np.linalg.norm(a) / np.linalg.norm(b), -1, 1))))


def find(m: trimesh.Trimesh, initial_axis, long_axis, inputs: dict | None = None, used_gumline: bool = False) -> dict:
    axis = np.asarray(initial_axis, float)
    axis /= np.linalg.norm(axis)
    rc = RayCaster(m)

    def U(d):
        d = d / np.linalg.norm(d)
        return undercut_area(m, d, rc) + LAMBDA * _angle(d, axis)

    dirs = _fibonacci_cap(axis, N_SAMPLES, MAX_ANGLE_DEG)
    scores = np.array([U(d) for d in dirs])
    u = np.cross(axis, [1.0, 0, 0] if abs(axis[0]) < 0.9 else [0, 1.0, 0])
    u /= np.linalg.norm(u)
    w = np.cross(axis, u)

    def vec(tp):
        t, p = np.radians(np.clip(tp[0], 0, MAX_ANGLE_DEG)), tp[1]
        return np.cos(t) * axis + np.sin(t) * (np.cos(p) * u + np.sin(p) * w)

    best_d, best_s = dirs[np.argmin(scores)], scores.min()
    for k in np.argsort(scores, kind="stable")[:TOP_K]:
        d0 = dirs[k]
        t0 = _angle(d0, axis)
        p0 = np.arctan2(d0 @ w, d0 @ u)
        r = minimize(lambda tp: U(vec(tp)), [t0, p0], method="Nelder-Mead",
                     options={"xatol": 0.05, "fatol": 1e-4, "maxiter": 60})
        if r.fun < best_s:
            best_s, best_d = float(r.fun), vec(r.x)
    best_d = best_d / np.linalg.norm(best_d)
    c = (m.triangles_center * m.area_faces[:, None]).sum(0) / m.area
    origin = c + best_d * (float(((m.vertices - c) @ best_d).max()) + 1.0)   # arrow anchor 1 mm above the tooth
    grid = [{"direction": np.round(d, 4).tolist(), "score": round(float(s), 4)} for d, s in zip(dirs, scores)]
    values = {"direction": np.round(best_d, 5).tolist(), "origin": np.round(origin, 3).tolist(),
              "angle_to_occlusal_axis_deg": round(_angle(best_d, axis), 2),
              "angle_to_long_axis_deg": round(_angle(best_d, np.asarray(long_axis, float)), 2),
              "residual_undercut_area_mm2": round(undercut_area(m, best_d, rc), 3),
              "undercut_area_along_occlusal_axis_mm2": round(undercut_area(m, axis, rc), 3),
              "occlusal_axis": np.round(axis, 5).tolist(), "search_grid": grid}
    status = "low_confidence" if used_gumline else "estimated"
    reason = ("no detected margin; region bounded by the gum line" if used_gumline
              else "geometric optimum, not a clinical decision")
    return result(status, values, reason, inputs=inputs,
                  parameters={"max_angle_deg": MAX_ANGLE_DEG, "samples": N_SAMPLES, "lambda_mm2_per_deg": LAMBDA,
                              "refine": f"Nelder-Mead on best {TOP_K}", "ray_backend": rc.backend})


class InsertionDirectionFinder:
    """InsertionDirectionFinder «control» of the class diagram."""
    find = staticmethod(find)
