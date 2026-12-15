"""Synthetic validation of the anatomical dimension algorithm (mathematical correctness only).

Every synthetic arch has an explicit anatomical frame: arch plane z = 0 (occlusal +z), target FDI 36 at the
origin, mesial neighbour 35 at +x (mesiodistal axis = x), distal neighbour 37 at -x, opposite-side teeth at
+y (buccal = -y, buccolingual axis = y). Every tooth is the same solid standing on z = 0; its bottom disc is
labelled gum, so the cervical reference is the ring at z = 0. Reference values are analytic:

  analytic_true  the continuous solid (e.g. cylinder area 2*pi*r*h + pi*r^2)
  mesh_exact     the same polygonal surface the algorithm receives, from closed-form polygon formulas

Error against mesh_exact is algorithm error. Error against analytic_true adds tessellation error.
Values are in native synthetic units; no physical unit is implied.

Usage: python ai_engine/scripts/validate_dimensions.py OUT_DIR
"""
import csv
import math
import sys
from pathlib import Path

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dental_ai.analysis.common import Arch  # noqa: E402
from dental_ai.analysis.dimensions import UnitEvidence, measure  # noqa: E402
from dental_ai.fdi import fdi_to_class  # noqa: E402

METRICS = ("mesiodistal_width", "buccolingual_width", "visible_crown_height", "tooth_surface_area")
LAYOUT = {36: (0, 0), 35: (10, 0), 37: (-10, 0), 45: (10, 16), 47: (-10, 16)}
TARGET = 36


# ------------------------------------------------------------------------------------------- solids

def box(a=6.0, b=4.0, h=5.0, subdivisions=0):
    """Returns (mesh, gum_mask, references). Bottom face is gum; MD = a, BL = b, height = h."""
    mesh = trimesh.creation.box([a, b, h])
    mesh.apply_translation([0, 0, h / 2])
    for _ in range(subdivisions):
        mesh = mesh.subdivide()
    gum = np.isclose(mesh.triangles_center[:, 2], 0)
    ref = {"mesiodistal_width": a, "buccolingual_width": b, "visible_crown_height": h,
           "tooth_surface_area": 2 * (a + b) * h + a * b}
    return mesh, gum, {"analytic_true": ref, "mesh_exact": ref}


def revolve(profile, n):
    """Surface of revolution from (r, z) profile, bottom ring at z = 0 upward; last point may be an apex (r = 0).
    Ring k vertex angles are 2*pi*j/n, so with n % 4 == 0 the x and y extents equal the ring diameter."""
    angles = 2 * np.pi * np.arange(n) / n
    vertices, rings = [[0.0, 0.0, 0.0]], []  # vertex 0: gum disc centre
    for r, z in profile:
        if r == 0:
            rings.append([len(vertices)])
            vertices.append([0.0, 0.0, z])
        else:
            rings.append(list(range(len(vertices), len(vertices) + n)))
            vertices.extend([[r * math.cos(t), r * math.sin(t), z] for t in angles])
    faces, gum = [], []
    for j in range(n):  # gum disc (normal -z)
        faces.append([0, rings[0][(j + 1) % n], rings[0][j]])
        gum.append(True)
    for lower, upper in zip(rings, rings[1:]):
        for j in range(n):
            a, b = lower[j], lower[(j + 1) % n]
            if len(upper) == 1:
                faces.append([a, b, upper[0]])
                gum.append(False)
            else:
                c, d = upper[(j + 1) % n], upper[j]
                faces += [[a, b, c], [a, c, d]]
                gum += [False, False]
    if len(rings[-1]) > 1:  # flat top cap
        top = len(vertices)
        vertices.append([0.0, 0.0, profile[-1][1]])
        for j in range(n):
            faces.append([rings[-1][j], rings[-1][(j + 1) % n], top])
            gum.append(False)
    mesh = trimesh.Trimesh(np.asarray(vertices), np.asarray(faces), process=False)
    return mesh, np.asarray(gum)


def polygon_area(profile, n):
    """Closed-form area of the revolved polygonal surface above the gum disc (planar isosceles trapezoids)."""
    half, total = math.pi / n, 0.0
    for (r0, z0), (r1, z1) in zip(profile, profile[1:]):
        chord0, chord1 = 2 * r0 * math.sin(half), 2 * r1 * math.sin(half)
        height = math.hypot(z1 - z0, (r0 - r1) * math.cos(half))
        total += n * 0.5 * (chord0 + chord1) * height
    r, _ = profile[-1]
    if r > 0:
        total += 0.5 * n * r * r * math.sin(2 * half)
    return total


def cylinder(r=3.0, h=5.0, n=64):
    profile = [(r, 0.0), (r, h)]
    mesh, gum = revolve(profile, n)
    widths = {"mesiodistal_width": 2 * r, "buccolingual_width": 2 * r, "visible_crown_height": h}
    return mesh, gum, {"analytic_true": widths | {"tooth_surface_area": 2 * math.pi * r * h + math.pi * r * r},
                       "mesh_exact": widths | {"tooth_surface_area": polygon_area(profile, n)}}


def domed(r=3.0, h=3.0, n=64, rings=16):
    """Cylinder of height h with a hemispherical cap: a crown-like curved surface."""
    profile = [(r, 0.0), (r, h)] + [(r * math.cos(t), h + r * math.sin(t))
                                    for t in np.linspace(0, math.pi / 2, rings + 1)[1:]]
    profile[-1] = (0.0, h + r)
    mesh, gum = revolve(profile, n)
    widths = {"mesiodistal_width": 2 * r, "buccolingual_width": 2 * r, "visible_crown_height": h + r}
    return mesh, gum, {"analytic_true": widths | {"tooth_surface_area": 2 * math.pi * r * h + 2 * math.pi * r * r},
                       "mesh_exact": widths | {"tooth_surface_area": polygon_area(profile, n)}}


# --------------------------------------------------------------------------------------------- arch

def arch(solid, *, transform=None, noise=0.0, island=None, seed=0):
    """Place identical solids at LAYOUT positions (coplanar centroids, explicit frame)."""
    mesh, gum, _ = solid
    meshes, labels = [], []
    for fdi, (x, y) in LAYOUT.items():
        m = mesh.copy()
        m.apply_translation([x, y, 0])
        meshes.append(m)
        labels.append(np.where(gum, 0, fdi_to_class(fdi, "lower")))
    if island is not None:  # detached fragment labelled as the target: unit cube centred at `island`
        cube = trimesh.creation.box([1, 1, 1])
        cube.apply_translation(island)
        meshes.append(cube)
        labels.append(np.full(len(cube.faces), fdi_to_class(TARGET, "lower")))
    combined = trimesh.util.concatenate(meshes)
    vertices = np.asarray(combined.vertices, dtype=float)
    if noise:
        vertices = vertices + np.random.default_rng(seed).normal(0, noise, vertices.shape)
    if transform is not None:
        vertices = trimesh.transformations.transform_points(vertices, transform)
    labels = np.concatenate(labels).astype(np.uint8)
    return Arch(vertices, np.asarray(combined.faces), labels, np.full(len(labels), 0.95), "lower")


def values(a: Arch, units=UnitEvidence()):
    r = measure(a, TARGET, scan_id="synthetic", segmentation_run_id="synthetic", label_variant="clean", units=units)
    return {scope: {m: r["regions"][scope][m]["value"] for m in METRICS} for scope in r["regions"]}, r


def rigid(seed):
    rng = np.random.default_rng(seed)
    t = trimesh.transformations.random_rotation_matrix(rng.random(3))
    t[:3, 3] = rng.uniform(-100, 100, 3)
    return t


# ------------------------------------------------------------------------------------------ scenarios

def scenarios():
    """Yields (group, name, solid, arch kwargs, expected scale for lengths, scope -> metric overrides)."""
    shapes = {"box": box(), "cylinder_n64": cylinder(), "domed_n64": domed()}
    for name, solid in shapes.items():
        yield "baseline", name, solid, {}, 1.0, {}
        for seed in (1, 2, 3):
            yield "rigid_transform", f"{name}_seed{seed}", solid, {"transform": rigid(seed)}, 1.0, {}
        for s in (0.1, 2.0, 25.0):
            yield "uniform_scale", f"{name}_s{s:g}", solid, {"transform": np.diag([s, s, s, 1.0])}, s, {}
        for sigma in (0.005, 0.02):
            yield "vertex_noise", f"{name}_sigma{sigma:g}", solid, {"noise": sigma, "seed": 11}, 1.0, {}
    for k in (1, 2):
        yield "resolution", f"box_subdivided{k}", box(subdivisions=k), {}, 1.0, {}
    for n in (16, 32, 128, 256):
        yield "resolution", f"cylinder_n{n}", cylinder(n=n), {}, 1.0, {}
        yield "resolution", f"domed_n{n}", domed(n=n, rings=max(4, n // 4)), {}, 1.0, {}
    # Detached unit cube 2 units above the crown top, inside the width extents: the full region gains its area
    # and reaches higher; the largest component is unchanged.
    b = box()
    yield ("fragmentation", "box_island", b, {"island": (0, 0, 5 + 2.5)}, 1.0,
           {"full_region": {"visible_crown_height": 5 + 3.0, "tooth_surface_area": 124 + 6.0}})


def run():
    rows = []
    for group, name, solid, kwargs, s, overrides in scenarios():
        got, _ = values(arch(solid, **kwargs))
        for kind, ref in solid[2].items():
            for scope, measured in got.items():
                for metric in METRICS:
                    expected = overrides.get(scope, {}).get(metric, ref[metric])
                    expected = expected * (s * s if metric == "tooth_surface_area" else s)
                    value = measured[metric]
                    error = None if value is None else value - expected
                    rows.append({"group": group, "scenario": name, "reference_kind": kind, "scope": scope,
                                 "metric": metric, "unit": "native_unit^2" if metric == "tooth_surface_area"
                                 else "native_unit", "reference": expected, "measured": value,
                                 "error": error, "abs_error": None if error is None else abs(error),
                                 "pct_error": None if error is None else 100 * error / expected})
    return rows


def summarise(rows):
    out = []
    keys = sorted({(r["group"], r["reference_kind"], r["metric"]) for r in rows})
    for group, kind, metric in keys:
        sel = [r for r in rows if (r["group"], r["reference_kind"], r["metric"]) == (group, kind, metric)
               and r["error"] is not None and r["scope"] == "largest_component"]
        if not sel:
            continue
        err = np.array([r["error"] for r in sel])
        pct = np.abs([r["pct_error"] for r in sel])
        out.append({"group": group, "reference_kind": kind, "metric": metric, "n": len(sel),
                    "mae": float(np.abs(err).mean()), "rmse": float(np.sqrt((err ** 2).mean())),
                    "max_abs_error": float(np.abs(err).max()), "mean_abs_pct_error": float(pct.mean()),
                    "max_abs_pct_error": float(pct.max())})
    return out


def write(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        for r in rows:
            w.writerow({k: (f"{v:.10g}" if isinstance(v, float) else v) for k, v in r.items()})


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    out.mkdir(parents=True, exist_ok=True)
    rows = run()
    write(out / "dimension_synthetic_rows.csv", rows)
    summary = summarise(rows)
    write(out / "dimension_synthetic_summary.csv", summary)
    for s in summary:
        print(f"{s['group']:16} {s['reference_kind']:13} {s['metric']:22} n={s['n']:2} MAE={s['mae']:.3g} "
              f"RMSE={s['rmse']:.3g} max%={s['max_abs_pct_error']:.3g}")
