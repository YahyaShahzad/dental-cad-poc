"""Analysis modules on synthetic meshes with known answers (ANALYSIS_METHODS §7)."""
import numpy as np
import pytest
import trimesh

from dental_ai.analysis import contacts, gumline, insertion, undercut
from dental_ai.analysis import margin as margin_mod
from dental_ai.analysis.common import Arch, chain_edges
from dental_ai.fdi import fdi_to_class


def revolve(profile_rz, sections=256) -> trimesh.Trimesh:
    m = trimesh.creation.revolve(np.asarray(profile_rz, float), sections=sections)
    m.merge_vertices()
    return m


def densify(profile, step=0.1):
    out = [profile[0]]
    for a, b in zip(profile[:-1], profile[1:]):
        n = max(1, int(np.ceil(np.linalg.norm(np.subtract(b, a)) / step)))
        out += [tuple(np.add(a, np.subtract(b, a) * k / n)) for k in range(1, n + 1)]
    return out


def arch_from(m, labels, jaw="lower"):
    return Arch(np.asarray(m.vertices), np.asarray(m.faces), np.asarray(labels, np.uint8),
                np.full(len(m.faces), 0.95, np.float32), jaw)


def test_chain_edges_loop_and_open():
    loop = np.array([[0, 1], [1, 2], [2, 3], [3, 0]])
    (ids, closed), = chain_edges(loop)
    assert closed and sorted(ids.tolist()) == [0, 1, 2, 3]
    (ids, closed), = chain_edges(np.array([[5, 6], [6, 7]]))
    assert not closed and ids.tolist() in ([5, 6, 7], [7, 6, 5])


def test_gumline_is_the_label_boundary_circle():
    # open cylinder r=4: gum below z=0, tooth 36 above
    m = revolve(densify([(4, -3), (4, 5), (0, 5)], 0.2))
    c = fdi_to_class(36, "lower")
    lab = np.where(m.triangles_center[:, 2] > 0, c, 0)
    r = gumline.extract(arch_from(m, lab), 36)
    v = r["values"]
    assert v["closed"] and v["fragments"] == 1 and r["status"] == "measured"
    assert abs(v["length_mm"] - 2 * np.pi * 4) < 0.05 * 2 * np.pi * 4
    assert gumline.extract(arch_from(m, lab), 35)["status"] == "unavailable"


def test_contacts_two_boxes_known_gap():
    a = trimesh.creation.box([8, 8, 8])
    b = trimesh.creation.box([8, 8, 8])
    b.apply_translation([8.10, 0, 0])
    a = a.subdivide().subdivide().subdivide()
    b = b.subdivide().subdivide().subdivide()
    m = trimesh.util.concatenate([a, b])
    lab = np.r_[np.full(len(a.faces), fdi_to_class(36, "lower")), np.full(len(b.faces), fdi_to_class(37, "lower"))]
    r = contacts.analyse(arch_from(m, lab), 36)
    d = r["values"]["distal"]
    assert d["neighbour_fdi"] == 37 and abs(d["min_gap_mm"] - 0.10) <= 0.005
    assert r["values"]["mesial"]["status"] == "unavailable"     # 35 missing: never bridged
    assert "no neighbour tooth segmented" in r["values"]["mesial"]["reason"]
    assert d["status"] in ("estimated", "low_confidence")


def tilt(deg):
    return trimesh.transformations.rotation_matrix(np.radians(deg), [1, 0, 0])


def test_insertion_finds_tilted_abutment_axis():
    # parallel-walled abutment (cylinder r=3, open bottom, flat top) tilted 10 degrees about x
    m = revolve(densify([(3, 0), (3, 6), (0, 6)], 0.25), sections=128)
    m.apply_transform(tilt(10))
    true_axis = tilt(10)[:3, :3] @ [0, 0, 1]
    r = insertion.find(m, [0, 0, 1], true_axis)
    d = np.array(r["values"]["direction"])
    ang = np.degrees(np.arccos(np.clip(d @ true_axis, -1, 1)))
    assert ang <= 1.0, ang
    assert r["values"]["residual_undercut_area_mm2"] < r["values"]["undercut_area_along_occlusal_axis_mm2"]


def test_undercut_inverted_cone_depth():
    # wider at the top (r 4) than at the bottom (r 3): along +z the whole side wall is undercut; max depth 1 mm
    m = revolve(densify([(3, 0), (4, 5), (0, 5)], 0.1), sections=256)
    r = undercut.analyse(m, np.arange(len(m.vertices)), [0, 0, 1])
    v = r["values"]
    assert abs(v["max_depth_mm"] - 1.0) <= 0.06, v["max_depth_mm"]
    side_area = np.pi * (3 + 4) * np.hypot(1, 5)
    assert abs(v["area_mm2"] - side_area) / side_area < 0.05
    m2 = revolve(densify([(4, 0), (3, 5), (0, 5)], 0.1), sections=256)   # tapered: no undercut
    assert undercut.analyse(m2, np.arange(len(m2.vertices)), [0, 0, 1])["values"]["area_mm2"] < 0.5


def test_margin_on_shouldered_preparation():
    # gum slopes up to the tooth (crease at z=0); tooth: r=4 z 0..1, shoulder at z=1 to r=3, prep r=3 to z=6
    prof = densify([(6, -3), (4, 0), (4, 1), (3, 1), (3, 6), (0, 6)], 0.1)
    m = revolve(prof, sections=360)
    c = fdi_to_class(36, "lower")
    cz = m.triangles_center[:, 2]
    cr = np.hypot(m.triangles_center[:, 0], m.triangles_center[:, 1])
    lab = np.where(cz < 0, 0, c)
    arch = arch_from(m, lab)
    gl = gumline.extract(arch, 36)
    ids = np.concatenate([l["vertex_ids"] for l in gl["values"]["loops"]])
    r, rg = margin_mod.detect(arch, 36, ids, axis=[0, 0, 1])
    assert r["status"] in ("measured", "low_confidence"), r["reason"]
    S = np.array(r["values"]["samples"])
    radial = np.hypot(S[:, 0], S[:, 1])
    # the margin is the shoulder's outer edge (r=4, z=1)
    assert np.abs(radial - 4).max() <= 0.15 and np.abs(S[:, 2] - 1).max() <= 0.15, (radial.min(), radial.max())
    assert len(r["values"]["control_points"]) == 24
    # an edit re-fits through the moved points and is "estimated"
    cp = np.array(r["values"]["control_points"])
    cp[0, 2] += 0.05
    e = margin_mod.refit(cp, rg.region, [0, 0, 1], rg.all_candidates)
    assert e["status"] == "estimated" and e["values"]["edited_by_user"]


def test_margin_not_found_on_smooth_dome():
    m = trimesh.creation.icosphere(5, radius=5)
    c = fdi_to_class(36, "lower")
    lab = np.where(m.triangles_center[:, 2] > -1, c, 0)
    arch = arch_from(m, lab)
    gl = gumline.extract(arch, 36)
    ids = np.concatenate([l["vertex_ids"] for l in gl["values"]["loops"]])
    r, _ = margin_mod.detect(arch, 36, ids, axis=[0, 0, 1])
    assert r["status"] in ("unavailable", "low_confidence")


def test_margin_fallback_starts_from_gum_line(monkeypatch):
    m = trimesh.creation.icosphere(5, radius=5)
    c = fdi_to_class(36, "lower")
    lab = np.where(m.triangles_center[:, 2] > -1, c, 0)
    arch = arch_from(m, lab)
    gl = gumline.extract(arch, 36)
    ids = np.concatenate([l["vertex_ids"] for l in gl["values"]["loops"]])
    r, _ = margin_mod.detect(arch, 36, ids, axis=[0, 0, 1])
    assert r["status"] == "low_confidence" and r["values"]["source"] == "gum_line"
    assert "starting curve" in r["reason"] and len(r["values"]["control_points"]) == 24
    monkeypatch.setattr(margin_mod, "FALLBACK", "none")
    r, _ = margin_mod.detect(arch, 36, ids, axis=[0, 0, 1])
    assert r["status"] == "unavailable"


def _unretracted_prep():
    """Prep wall (r=3.5) that runs smoothly into a tooth-gum groove (floor r=4.2, z=-0.3) and up a gum crest
    (r=5.4, z=0.9): the shape of a scan taken without gum retraction (no finish-line edge visible)."""
    prof = [(0, 6), (3.3, 6)]
    prof += [(3.5, 5.8), (3.5, 0.8)]
    # quarter circle from the wall into the floor, then up to the crest and down the gum slope
    a = np.linspace(np.pi, 1.5 * np.pi, 20)
    prof += [(4.2 + 0.7 * np.cos(x), 0.4 + 0.7 * np.sin(x)) for x in a]          # ends at (4.2, -0.3)
    a = np.linspace(1.5 * np.pi, 2 * np.pi, 20)[1:]
    prof += [(4.2 + 0.5 * np.cos(x), 0.2 + 0.5 * np.sin(x)) for x in a]          # rises to (4.7, 0.2)
    a = np.linspace(np.pi, 0, 30)[1:]
    prof += [(5.4 + 0.7 * np.cos(x), 0.2 + 0.7 * np.sin(x)) for x in a]          # rounded gum crest (a convex ridge)
    prof += [(6.1, -3)]
    return revolve(densify(prof[::-1], 0.08), sections=360)


def test_margin_on_groove_floor_when_no_edge_is_visible():
    m = _unretracted_prep()
    c = fdi_to_class(36, "lower")
    cr = np.hypot(m.triangles_center[:, 0], m.triangles_center[:, 1])
    lab = np.where(cr < 4.0, c, 0)              # the model's boundary sits on the wall, above the floor
    arch = arch_from(m, lab)
    gl = gumline.extract(arch, 36)
    ids = np.concatenate([l["vertex_ids"] for l in gl["values"]["loops"]])
    r, rg = margin_mod.detect(arch, 36, ids, axis=[0, 0, 1])
    assert r["values"]["source"] == "groove_floor", r["reason"]
    assert r["status"] in ("estimated", "low_confidence") and "groove" in r["reason"]
    S = np.array(r["values"]["samples"])
    radial = np.hypot(S[:, 0], S[:, 1])
    assert np.abs(radial - 4.2).max() <= 0.2 and np.abs(S[:, 2] + 0.3).max() <= 0.1, (radial.min(), S[:, 2].min())
    assert r["values"]["coverage"] >= 0.85 and r["status"] == "estimated"
    # editing keeps working on the groove result
    e = margin_mod.refit(np.array(r["values"]["control_points"]), rg.region, [0, 0, 1], rg.all_candidates)
    assert e["status"] == "estimated"


def test_groove_can_be_switched_off(monkeypatch):
    m = _unretracted_prep()
    c = fdi_to_class(36, "lower")
    lab = np.where(np.hypot(m.triangles_center[:, 0], m.triangles_center[:, 1]) < 4.0, c, 0)
    arch = arch_from(m, lab)
    ids = np.concatenate([l["vertex_ids"] for l in gumline.extract(arch, 36)["values"]["loops"]])
    monkeypatch.setattr(margin_mod, "GROOVE", False)
    r, _ = margin_mod.detect(arch, 36, ids, axis=[0, 0, 1])
    assert r["values"]["source"] != "groove_floor" and r["status"] == "low_confidence"
