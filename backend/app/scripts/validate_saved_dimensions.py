"""Read-only discrepancy check on saved segmentations (no inference, no writes to storage or database).

For each case number given, loads the saved raw and clean labels of the latest succeeded segmentation of the
target tooth's scan through the dimensions worker's integrity-checked loader, measures both label variants with
unconfirmed units (native scan units) and prints CSV rows. Differences between variants or scopes are
discrepancies between methods, not accuracy errors: there is no ground truth.

Usage: python -m app.scripts.validate_saved_dimensions 1001 1002 1003 > saved.csv
"""
import csv
import sys

from dental_ai.analysis import dimensions

from ..db.session import session_factory
from ..domain.models import Case
from ..schemas.dimensions import DimensionInputs
from ..services import dimensions_service
from ..pipeline.dimensions_worker import _load_arch

METRICS = ("mesiodistal_width", "buccolingual_width", "visible_crown_height", "tooth_surface_area",
           "connected_component_count")


def main(numbers: list[int]) -> None:
    out = csv.writer(sys.stdout)
    out.writerow(["case_number", "target_fdi", "scan_id", "segmentation_run_id", "comparison", "metric", "unit",
                  "a_label", "a_value", "b_label", "b_value", "abs_discrepancy", "pct_discrepancy_of_a"])
    with session_factory()() as db:
        for number in numbers:
            case = db.query(Case).filter(Case.case_number == number).one()
            scan, seg = dimensions_service.target_segmentation(case, list(case.jobs))
            if seg is None or seg.status != "succeeded":
                print(f"case {number}: no succeeded segmentation", file=sys.stderr)
                continue
            results = {}
            for variant in ("raw", "clean"):
                selected = DimensionInputs(case_id=str(case.case_id), scan_id=str(scan.scan_id),
                                           target_fdi=case.target_fdi, segmentation_run_id=str(seg.job_id),
                                           label_variant=variant, algorithm_version=dimensions.ALGORITHM_VERSION,
                                           units={"status": "unconfirmed"})
                arch = _load_arch(scan, seg, selected)
                results[variant] = dimensions.measure(arch, case.target_fdi, scan_id=str(scan.scan_id),
                                                      segmentation_run_id=str(seg.job_id), label_variant=variant)
            pairs = [(f"{v}:full_region vs {v}:largest_component", (v, "full_region"), (v, "largest_component"))
                     for v in ("raw", "clean")]
            pairs += [(f"raw vs clean:{s}", ("raw", s), ("clean", s)) for s in ("full_region", "largest_component")]
            for comparison, a, b in pairs:
                for metric in METRICS:
                    ma = results[a[0]]["regions"][a[1]][metric]
                    mb = results[b[0]]["regions"][b[1]][metric]
                    va, vb = ma["value"], mb["value"]
                    diff = None if va is None or vb is None else abs(va - vb)
                    pct = None if diff is None or not va else 100 * diff / abs(va)
                    out.writerow([number, case.target_fdi, scan.scan_id, seg.job_id, comparison, metric, ma["unit"],
                                  ":".join(a), va, ":".join(b), vb, diff, pct])


if __name__ == "__main__":
    main([int(n) for n in sys.argv[1:]])
