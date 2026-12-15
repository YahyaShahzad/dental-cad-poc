"""Validate the pinned segmentation artifacts before measuring the original scan."""
import hashlib
import logging
import os
import tempfile
from time import perf_counter

import numpy as np
from dental_ai.analysis import dimensions
from dental_ai.analysis.common import Arch
from dental_ai.fdi import NUM_CLASSES
from dental_ai.io import faces_hash, load_scan

from ..domain.models import Job
from ..gateways.storage import get_storage, job_result_key, seg_key
from ..schemas.dimensions import DimensionInputs, DimensionsResult
from ..services import case_service, dimensions_service, job_queue

log = logging.getLogger(__name__)
PHYSICAL_METRICS = ("mesiodistal_width", "buccolingual_width", "visible_crown_height", "tooth_surface_area",
                    "surface_centroid")
COMPARISON_THRESHOLD = 0.05
STL_TRIANGLE = np.dtype([("normal", "<f4", (3,)), ("vertices", "<f4", (3, 3)), ("attribute", "<u2")])


class IntegrityError(Exception):
    pass


def file_sha256(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _verify_legacy_mesh(storage, seg_id, scan):
    # The historical viewer STL stores the original triangles in face order.
    mesh = storage.get(seg_key(seg_id, "mesh.stl"))
    count = len(scan.F)
    if (len(mesh) != 84 + count * STL_TRIANGLE.itemsize or int.from_bytes(mesh[80:84], "little") != count
            or not np.array_equal(np.frombuffer(mesh, STL_TRIANGLE, offset=84)["vertices"],
                                  scan.V[scan.F].astype("<f4"))):
        raise IntegrityError("Saved segmentation mesh does not match the original ordered scan triangles.")


def _load_arch(scan, seg, selected: DimensionInputs) -> Arch:
    storage = get_storage()
    if (seg.case_id != scan.case_id or str(scan.scan_id) != selected.scan_id
            or job_queue.params(seg).get("scan_id") != selected.scan_id):
        raise IntegrityError("The segmentation run belongs to a different scan or case.")
    summary = storage.get_json_or_none(seg_key(seg.job_id, "summary.json")) or {}
    name = "labels_raw.u8" if selected.label_variant == "raw" else "labels.u8"
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, f"scan.{scan.format}")
        storage.download(scan.file_key, path)
        loaded = load_scan(path)
        if (summary.get("jaw") != scan.jaw or summary.get("faces_original") != len(loaded.F)
                or summary.get("faces_sha256") != faces_hash(loaded.F)):
            raise IntegrityError("Segmentation jaw, face count or face-order hash does not match the original scan.")
        labels = storage.get(seg_key(seg.job_id, name))
        confidence = storage.get(seg_key(seg.job_id, "confidence.f16"))
        if "source_integrity" in summary:
            source = summary["source_integrity"]
            digests = source.get("artifact_sha256", {})
            if (source.get("scan_id") != selected.scan_id or source.get("segmentation_run_id") != selected.segmentation_run_id
                    or source.get("scan_sha256") != file_sha256(path)
                    or digests.get(name) != hashlib.sha256(labels).hexdigest()
                    or digests.get("confidence.f16") != hashlib.sha256(confidence).hexdigest()):
                raise IntegrityError("Scan or segmentation artifact identity/checksum does not match the recorded run.")
        else:
            _verify_legacy_mesh(storage, seg.job_id, loaded)
    label_array = np.frombuffer(labels, dtype=np.uint8)
    if (len(label_array) != len(loaded.F) or len(confidence) != 2 * len(loaded.F)
            or np.any(label_array >= NUM_CLASSES)):
        raise IntegrityError("The selected labels or confidence do not correspond to the scan faces.")
    if "source_integrity" not in summary and selected.label_variant == "clean":
        expected = {t["class"]: t["face_count"] for t in summary.get("teeth", [])}
        counts = np.bincount(label_array, minlength=NUM_CLASSES)
        if {c: int(counts[c]) for c in range(1, NUM_CLASSES) if counts[c]} != expected:
            raise IntegrityError("Saved clean labels do not match the segmentation summary's tooth counts.")
    return Arch(loaded.V, loaded.F, label_array, np.frombuffer(confidence, dtype="<f2").astype(float), scan.jaw)


def _result(selected: DimensionInputs, arch: Arch, started: float) -> dict:
    identity = selected.model_dump()
    data = dimensions.measure(arch, selected.target_fdi, scan_id=selected.scan_id,
                              segmentation_run_id=selected.segmentation_run_id, label_variant=selected.label_variant,
                              units=dimensions.UnitEvidence(**identity["units"]))
    full, largest = data["regions"]["full_region"], data["regions"]["largest_component"]
    differences = {}
    for name in PHYSICAL_METRICS[:-1]:
        a, b = full[name]["value"], largest[name]["value"]
        if a is not None and b is not None:
            differences[name] = abs(a - b) / abs(a) if a else 0.0
    significant = [name for name, difference in differences.items() if difference >= COMPARISON_THRESHOLD]
    data["component_comparison"] = {"relative_difference_threshold": COMPARISON_THRESHOLD,
                                    "relative_differences": differences, "significant_metrics": significant}
    records = [region[name] for region in (full, largest) for name in PHYSICAL_METRICS]
    statuses = {m["quality_status"] for m in records}
    status = ("unavailable" if statuses == {"unavailable"} else
              "low_confidence" if significant or statuses & {"unavailable", "low_confidence"} else
              "estimated" if "estimated" in statuses else "measured")
    reasons = list(dict.fromkeys(m["warning_reason"] for m in records if m["warning_reason"]))
    if significant:
        reasons.insert(0, "Full-region and largest-component measurements differ by at least 5%: "
                       + ", ".join(significant) + ".")
    return DimensionsResult(status=status, reason=" ".join(reasons) or None, inputs=selected,
                            values=data | {"case_id": selected.case_id},
                            processing_time_ms=round((perf_counter() - started) * 1000, 3)).model_dump(mode="json")


def _is_current(case, jobs, job, selected):
    return (dimensions_service.current(case, jobs) == job
            and dimensions_service.matches(case, jobs, selected.model_dump()))


def run(db, job: Job) -> None:
    case = case_service.lock_case(db, job.case_id)
    job = db.get(Job, job.job_id, with_for_update=True, populate_existing=True)
    if job.status != "queued":
        db.commit()
        return
    selected = DimensionInputs.model_validate(dimensions_service.inputs(job))
    jobs = job_queue.latest(db, case.case_id)
    if not _is_current(case, jobs, job, selected):
        job_queue.set_status(db, job, "cancelled", "The dimensions request was superseded or segmentation is not ready.")
        db.commit()
        return
    scan, seg = dimensions_service.target_segmentation(case, jobs)
    job.model_version = seg.model_version
    job_queue.set_status(db, job, "running")
    db.commit()

    started = perf_counter()
    failure = None
    try:
        result = _result(selected, _load_arch(scan, seg, selected), started)
    except Exception as exc:
        if isinstance(exc, IntegrityError):
            failure = str(exc)
        else:
            log.exception("Dimensions job %s could not read or measure its inputs", job.job_id)
            failure = "The saved scan or segmentation could not be read or measured."
        result = DimensionsResult(status="unavailable", reason=failure, inputs=selected, values=None,
                                  processing_time_ms=round((perf_counter() - started) * 1000, 3)).model_dump(mode="json")

    case = case_service.lock_case(db, job.case_id)
    if _is_current(case, job_queue.latest(db, case.case_id), job, selected):
        get_storage().put_json(job_result_key(job.job_id), result)
        job_queue.set_status(db, job, "failed" if failure else "succeeded", failure)
        case_service.refresh_status(db, case)
    else:
        job_queue.set_status(db, job, "cancelled", "The dimensions request was superseded during processing.")
    db.commit()
