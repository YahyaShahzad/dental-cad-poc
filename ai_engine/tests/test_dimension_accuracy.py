"""Mathematical correctness of the dimension algorithm on synthetic solids with analytic references.
This does not establish anatomical or clinical accuracy (docs/MEASUREMENT_VALIDATION.md)."""
import importlib.util
from pathlib import Path

import numpy as np
import pytest

from dental_ai.analysis.dimensions import UnitEvidence

_spec = importlib.util.spec_from_file_location(
    "validate_dimensions", Path(__file__).resolve().parents[1] / "scripts" / "validate_dimensions.py")
vd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vd)


@pytest.fixture(scope="module")
def rows():
    return vd.run()


def select(rows, **match):
    return [r for r in rows if all(r[k] == v for k, v in match.items())]


@pytest.mark.parametrize("group", ["baseline", "rigid_transform", "uniform_scale", "resolution", "fragmentation"])
def test_algorithm_matches_the_polygonal_reference(rows, group):
    sel = select(rows, group=group, reference_kind="mesh_exact")
    assert sel and all(r["measured"] is not None for r in sel)
    assert max(abs(r["pct_error"]) for r in sel) < 1e-9


def test_lengths_scale_by_s_and_area_by_s_squared(rows):
    for name in ("box", "cylinder_n64", "domed_n64"):
        base = {r["metric"]: r["measured"] for r in select(rows, scenario=name, reference_kind="mesh_exact",
                                                            scope="largest_component")}
        for s in (0.1, 2.0, 25.0):
            got = {r["metric"]: r["measured"] for r in select(rows, scenario=f"{name}_s{s:g}",
                                                               reference_kind="mesh_exact", scope="largest_component")}
            for metric, value in got.items():
                power = 2 if metric == "tooth_surface_area" else 1
                assert value == pytest.approx(base[metric] * s ** power, rel=1e-12)


def test_tessellation_error_is_separate_and_converges(rows):
    for shape in ("cylinder", "domed"):
        errors = [abs(select(rows, scenario=f"{shape}_n{n}", reference_kind="analytic_true", scope="largest_component",
                             metric="tooth_surface_area")[0]["pct_error"]) for n in (16, 32, 128, 256)]
        assert errors == sorted(errors, reverse=True) and errors[-1] < 0.01  # polygon area < true area, O(1/n^2)
        for n in (16, 256):
            exact = select(rows, scenario=f"{shape}_n{n}", reference_kind="mesh_exact", scope="largest_component",
                           metric="tooth_surface_area")[0]
            assert abs(exact["pct_error"]) < 1e-9


def test_vertex_noise_stays_within_noise_scale(rows):
    for r in select(rows, group="vertex_noise", reference_kind="mesh_exact"):
        sigma = float(r["scenario"].rsplit("sigma", 1)[1])
        if r["metric"] == "tooth_surface_area":
            assert abs(r["pct_error"]) < 3
        else:
            assert r["abs_error"] <= 10 * sigma


def test_fragment_changes_only_the_full_region(rows):
    full = {r["metric"]: r for r in select(rows, scenario="box_island", reference_kind="mesh_exact", scope="full_region")}
    main = {r["metric"]: r for r in select(rows, scenario="box_island", reference_kind="mesh_exact",
                                           scope="largest_component")}
    assert full["visible_crown_height"]["measured"] == pytest.approx(8) and full["tooth_surface_area"]["measured"] == pytest.approx(130)
    assert main["visible_crown_height"]["measured"] == pytest.approx(5) and main["tooth_surface_area"]["measured"] == pytest.approx(124)


def test_unit_evidence_scales_reported_values_and_unconfirmed_stays_native():
    a = vd.arch(vd.box())
    native, r = vd.values(a)
    assert r["regions"]["largest_component"]["mesiodistal_width"]["unit"] == "native_unit"
    declared, d = vd.values(a, UnitEvidence("declared", 0.5, "synthetic declaration"))
    assert d["regions"]["largest_component"]["mesiodistal_width"]["unit"] == "mm"
    for metric, value in declared["largest_component"].items():
        power = 2 if metric == "tooth_surface_area" else 1
        assert value == pytest.approx(native["largest_component"][metric] * 0.5 ** power)


def test_summary_reports_mae_rmse_per_metric(rows):
    summary = vd.summarise(rows)
    assert {s["metric"] for s in summary} == set(vd.METRICS)
    for s in summary:
        assert s["rmse"] >= s["mae"] >= 0 and np.isfinite(s["max_abs_pct_error"])
