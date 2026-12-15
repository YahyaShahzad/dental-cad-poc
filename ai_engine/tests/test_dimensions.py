import json
import os
from pathlib import Path

import numpy as np
import pytest
import trimesh

from dental_ai.analysis.common import Arch
from dental_ai.analysis.dimensions import ALGORITHM_VERSION, UnitEvidence, measure
from dental_ai.extraction import tooth_table
from dental_ai.fdi import fdi_to_class
from dental_ai.io import faces_hash, load_scan

VERIFIED = UnitEvidence("verified", 1, "synthetic coordinates")


def boxed_arch(jaw="lower", *, missing=(), fragment=False, hole=False):
    # The box sidewalls and top form the visible tooth. The shared bottom ring
    # at z=0 is the cervical label boundary, with its bottom faces labelled gum.
    q, opposite = (30, 40) if jaw == "lower" else (10, 20)
    teeth = {q + 6: (0, 0), q + 5: (10, 0), q + 7: (-10, 0), opposite + 5: (10, 16), opposite + 7: (-10, 16)}
    meshes, labels = [], []
    for fdi, (x, y) in teeth.items():
        if fdi in missing:
            continue
        mesh = trimesh.creation.box([6, 4, 5])
        mesh.apply_translation([x, y, 2.5])
        if hole and fdi == q + 6:
            keep = np.ones(len(mesh.faces), dtype=bool)
            keep[np.flatnonzero(mesh.triangles_center[:, 2] == 5)[0]] = False
            mesh.update_faces(keep)
        labels.extend(np.where(mesh.triangles_center[:, 2] == 0, 0, fdi_to_class(fdi, jaw)))
        meshes.append(mesh)
    if fragment:
        island = trimesh.creation.box([1, 1, 1])
        island.apply_translation([12, 5, 8])
        labels.extend([fdi_to_class(q + 6, jaw)] * len(island.faces))
        meshes.append(island)
    mesh = trimesh.util.concatenate(meshes)
    return Arch(mesh.vertices, mesh.faces, np.asarray(labels), np.full(len(labels), 0.95), jaw), q + 6


def run(arch, fdi, units=VERIFIED, variant="clean"):
    return measure(arch, fdi, scan_id="scan-a", segmentation_run_id="seg-a", label_variant=variant, units=units)


def assert_endpoints(record, scale=1):
    direction = np.asarray(record["axis"]["direction"])
    assert np.linalg.norm(direction) == pytest.approx(1)
    endpoints = record["endpoints"]
    start, end = np.asarray(endpoints["start"]), np.asarray(endpoints["end"])
    assert (end - start) * scale == pytest.approx(direction * record["value"])
    for name, point in record["surface_support"].items():
        assert np.dot(np.asarray(point) - endpoints[name], direction) == pytest.approx(0, abs=1e-8)


@pytest.mark.parametrize("jaw,angle", [("lower", 0), ("lower", 0.73), ("upper", np.pi), ("upper", 1.1)])
def test_box_dimensions_and_anatomical_directions(jaw, angle):
    arch, fdi = boxed_arch(jaw)
    rotation = trimesh.transformations.rotation_matrix(angle, [2, -3, 1])[:3, :3]
    translation = np.array([470, -123, 65])
    arch.V = arch.V @ rotation.T + translation
    result = run(arch, fdi)
    m = result["regions"]["full_region"]
    assert m == result["regions"]["largest_component"]
    for name, value, axis in (("mesiodistal_width", 6, [1, 0, 0]), ("buccolingual_width", 4, [0, -1, 0]),
                              ("visible_crown_height", 5, [0, 0, 1])):
        record = m[name]
        assert record["value"] == pytest.approx(value)
        assert record["axis"]["direction"] == pytest.approx(rotation @ axis)
        assert record["quality_status"] == "estimated"
        assert record["target_fdi"] == fdi and record["algorithm_version"] == ALGORITHM_VERSION
        assert (record["scan_id"], record["segmentation_run_id"], record["label_variant"]) == ("scan-a", "seg-a", "clean")
        assert_endpoints(record)
    assert m["tooth_surface_area"]["value"] == pytest.approx(124)
    assert m["surface_centroid"]["value"] == pytest.approx(rotation @ [0, 0, 370 / 124] + translation)
    assert m["connected_component_count"]["value"] == 1
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("jaw,target", [("lower", 46), ("upper", 26)])
def test_opposite_quadrant_mesial_direction(jaw, target):
    arch, _ = boxed_arch(jaw)
    # Relabel the synthetic opposite arch to have an actual adjacent mesial
    # tooth on -X and an opposite side situated on +Y.
    arch.V *= [-1, -1, 1]
    q, opposite = divmod(target, 10)[0], 3 if jaw == "lower" else 1
    original = arch.labels.copy()
    for a, b in ((6, 6), (5, 5), (7, 7)):
        arch.labels[original == fdi_to_class(opposite * 10 + a, jaw)] = fdi_to_class(q * 10 + b, jaw)
    for n in (5, 7):
        arch.labels[original == fdi_to_class(q * 10 + n, jaw)] = fdi_to_class(opposite * 10 + n, jaw)
    m = run(arch, target)["regions"]["largest_component"]
    assert m["mesiodistal_axis"]["value"] == pytest.approx([-1, 0, 0])
    assert m["buccolingual_axis"]["value"] == pytest.approx([0, 1, 0])


def test_fragment_scope_reuses_frame_and_keeps_original_labels():
    arch, fdi = boxed_arch(fragment=True)
    labels, vertices, faces = arch.labels.copy(), arch.V.copy(), arch.F.copy()
    r = run(arch, fdi, variant="raw")
    full, largest = r["regions"]["full_region"], r["regions"]["largest_component"]
    assert [p["face_count"] for p in r["components"]] == [10, 12]  # sorted by area, not by face count
    assert [p["area_fraction"] for p in r["components"]] == pytest.approx([124 / 130, 6 / 130])
    assert full["connected_component_count"]["value"] == 2 and largest["connected_component_count"]["value"] == 1
    assert full["mesiodistal_width"]["value"] == pytest.approx(15.5)
    assert largest["mesiodistal_width"]["value"] == pytest.approx(6)
    assert full["visible_crown_height"]["value"] == pytest.approx(8.5)
    assert largest["visible_crown_height"]["value"] == pytest.approx(5)
    assert full["tooth_surface_area"]["value"] == pytest.approx(130)
    assert largest["tooth_surface_area"]["value"] == pytest.approx(124)
    assert "disconnected_fragments" in full["mesiodistal_width"]["warning_codes"]
    assert full["mesiodistal_width"]["axis"] == largest["mesiodistal_width"]["axis"]
    assert np.array_equal(arch.labels, labels) and np.array_equal(arch.V, vertices) and np.array_equal(arch.F, faces)
    assert "size_mm" in next(row for row in tooth_table(arch.V, arch.F, arch.labels, arch.confidence, arch.jaw)
                             if row["fdi"] == fdi)


def test_missing_neighbours_and_invalid_or_missing_targets():
    arch, fdi = boxed_arch(missing=(35,))
    m = run(arch, fdi)["regions"]["full_region"]
    assert "missing_neighbours" in m["mesiodistal_width"]["warning_codes"]
    assert m["mesiodistal_width"]["value"] == pytest.approx(6)
    arch, fdi = boxed_arch(missing=(35, 37))
    m = run(arch, fdi)["regions"]["full_region"]
    assert m["mesiodistal_width"]["quality_status"] == "unavailable"
    assert m["tooth_surface_area"]["value"] == pytest.approx(124)
    for target, code in [(35, "missing_target"), (16, "invalid_target"), (39, "invalid_target"), (None, "invalid_target")]:
        m = run(arch, target)["regions"]["full_region"]
        assert all(record["value"] is None and code in record["warning_codes"] for record in m.values())


def test_open_and_irregular_surfaces_are_flagged():
    arch, fdi = boxed_arch(hole=True)
    m = run(arch, fdi)["regions"]["full_region"]
    assert m["tooth_surface_area"]["value"] == pytest.approx(112)
    assert {"incomplete_geometry", "irregular_boundary"} <= set(m["tooth_surface_area"]["warning_codes"])

    arch, fdi = boxed_arch()
    idx = np.flatnonzero(arch.labels == arch.cls(fdi))[0]
    arch.F = np.vstack([arch.F, arch.F[idx]])
    arch.labels = np.r_[arch.labels, arch.cls(fdi)]
    arch.confidence = np.r_[arch.confidence, 0.95]
    m = run(arch, fdi)["regions"]["full_region"]
    assert m["connected_component_count"]["value"] == 1
    assert "irregular_boundary" in m["tooth_surface_area"]["warning_codes"]

    angles = np.arange(20) * (2 * np.pi / 20)
    radii = np.tile([3, 1], 10)
    vertices = np.column_stack((radii * np.cos(angles), radii * np.sin(angles), np.zeros(20)))
    rim = np.arange(20)
    faces = np.column_stack((np.full(20, 20), rim, np.roll(rim, -1)))
    arch = Arch(np.vstack((vertices, [0, 0, 0])), faces, np.full(20, fdi_to_class(fdi, "lower")),
                np.ones(20), "lower")
    m = run(arch, fdi)["regions"]["full_region"]
    assert "ragged_boundary" in m["tooth_surface_area"]["warning_codes"]


def test_missing_cervical_reference_does_not_guess_crown_height():
    arch, fdi = boxed_arch()
    arch.labels[:12] = arch.cls(fdi)  # target's entire closed box, without a gum seam
    m = run(arch, fdi)["regions"]["full_region"]
    assert m["visible_crown_height"]["value"] is None
    assert "cervical_reference_unavailable" in m["visible_crown_height"]["warning_codes"]
    assert m["tooth_surface_area"]["value"] == pytest.approx(148)


def test_declared_and_unconfirmed_units_preserve_viewer_coordinates():
    arch, fdi = boxed_arch()
    unknown = run(arch, fdi, UnitEvidence())["regions"]["full_region"]
    declared = run(arch, fdi, UnitEvidence("declared", 2.5, "scanner export declaration"))["regions"]["full_region"]
    assert unknown["mesiodistal_width"]["unit"] == "native_unit"
    assert "units_unconfirmed" in unknown["mesiodistal_width"]["warning_codes"]
    assert declared["mesiodistal_width"]["unit"] == "mm"
    assert declared["mesiodistal_width"]["value"] == pytest.approx(15)
    assert declared["tooth_surface_area"]["value"] == pytest.approx(124 * 2.5**2)
    assert declared["surface_centroid"]["native_point"] == unknown["surface_centroid"]["value"]
    assert declared["mesiodistal_width"]["endpoints"] == unknown["mesiodistal_width"]["endpoints"]
    assert_endpoints(declared["mesiodistal_width"], scale=2.5)
    with pytest.raises(ValueError):
        UnitEvidence("verified", 1)
    with pytest.raises(ValueError):
        UnitEvidence("unconfirmed", 1, "guessed from file type")


def test_saved_segmentation_fixtures():
    root = os.getenv("DENTAL_DIMENSIONS_FIXTURE_DIR")
    if root is None:
        pytest.skip("set DENTAL_DIMENSIONS_FIXTURE_DIR to local saved segmentation data")
    folders = sorted(Path(root).glob("*/summary.json"))
    assert folders, "configured fixture directory contains no saved runs"
    for path in folders:
        summary = json.loads(path.read_text())
        folder = path.parent
        scan = load_scan(str(next(folder.glob("original.*"))))
        assert len(scan.F) == summary["faces_original"] and faces_hash(scan.F) == summary["faces_sha256"]
        confidence = np.fromfile(folder / "confidence.f16", np.float16).astype(np.float64)
        tooth = next((row for row in summary["teeth"] if row["fdi"] in (16, 26, 36, 46)), summary["teeth"][0])
        fdi = tooth["fdi"]
        for variant, name in (("clean", "labels.u8"), ("raw", "labels_raw.u8")):
            labels = np.fromfile(folder / name, np.uint8)
            arch = Arch(scan.V, scan.F, labels, confidence, summary["jaw"])
            r = measure(arch, fdi, scan_id=(folder / "scan-id.txt").read_text(), segmentation_run_id=folder.name,
                        label_variant=variant)
            full, largest = r["regions"]["full_region"], r["regions"]["largest_component"]
            print(summary["jaw"], fdi, variant, [(s, round(full[s]["value"], 3) if full[s]["value"] is not None else None,
                                                 round(largest[s]["value"], 3) if largest[s]["value"] is not None else None)
                                                for s in ("mesiodistal_width", "buccolingual_width", "visible_crown_height",
                                                          "tooth_surface_area", "connected_component_count")],
                  full["mesiodistal_width"]["warning_codes"])
            if variant == "clean":
                assert sum(part["face_count"] for part in r["components"]) == tooth["face_count"]
                assert full["tooth_surface_area"]["value"] > 0
            if r["components"]:
                assert full["tooth_surface_area"]["value"] >= largest["tooth_surface_area"]["value"]
                assert sum(part["area_fraction"] for part in r["components"]) == pytest.approx(1)
                for metric_name in ("mesiodistal_width", "buccolingual_width", "visible_crown_height"):
                    if full[metric_name]["value"] is not None:
                        assert_endpoints(full[metric_name])
            json.dumps(r, allow_nan=False)
