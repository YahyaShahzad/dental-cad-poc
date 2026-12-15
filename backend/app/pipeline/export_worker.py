"""ExportController worker side (StlExporter): zip bundle + metadata sidecar, export_file row, usage record."""
import io
import json
import os
import tempfile
import uuid
import zipfile

import numpy as np
from sqlalchemy import func, select

from ..domain.models import Case, Design, ExportFile, Job
from ..gateways.storage import get_storage, job_result_key, seg_key, tooth_key
from ..services import unit_labels, audit_service, case_service, job_queue, metering_service
from .pipeline_worker import UserFacingError, session

DISCLAIMER = "Research prototype. Not a medical device. Results are not clinically validated."


def _seg_jobs(case: Case) -> dict[str, tuple[Job, object]]:
    latest = case_service.latest_by_key(list(case.jobs))
    out = {}
    for s in case.scans:
        j = latest.get(("segmentation", str(s.scan_id)))
        if j and j.status == "succeeded":
            out[s.jaw] = (j, s)
    return out


def labelled_ply(scan, seg_job: Job, tmp: str) -> bytes:
    """Original mesh (original vertex/face order after merge_vertices) with per-face class, FDI and colour."""
    import trimesh
    from dental_ai.fdi import class_to_fdi
    from dental_ai.io import load_scan
    st = get_storage()
    path = os.path.join(tmp, f"scan.{scan.format}")
    st.download(scan.file_key, path)
    loaded = load_scan(path)
    labels = np.frombuffer(st.get(seg_key(seg_job.job_id, "labels.u8")), np.uint8)
    fdi = np.array([0] + [class_to_fdi(c, scan.jaw) for c in range(1, 17)], np.int32)[labels]
    palette = np.array([[236, 213, 208, 255]] + [
        [int(255 * x) for x in __import__("matplotlib").colormaps["turbo"](i / 15)] for i in range(16)], np.uint8)
    m = trimesh.Trimesh(loaded.V, loaded.F, process=False, face_colors=palette[labels])
    m.face_attributes["label"] = labels.astype(np.int32)
    m.face_attributes["fdi"] = fdi
    return m.export(file_type="ply", include_attributes=True)


def run(job_id: str) -> None:
    st = get_storage()
    with session() as db:
        job = db.get(Job, uuid.UUID(job_id))
        if job is None or job.status != "queued":
            return
        case: Case = job.case
        params = job_queue.params(job)
        items = params.get("items") or []
        job_queue.set_status(db, job, "running")
        db.commit()
        segs = _seg_jobs(case)
        if not segs:
            raise UserFacingError("nothing to export: no finished segmentation")
        latest = case_service.latest_by_key(list(case.jobs))
        files: list[str] = []
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z, tempfile.TemporaryDirectory() as tmp:
            teeth = []
            for it in items:
                if it.startswith("tooth_stl:"):
                    teeth.append(int(it.split(":", 1)[1]))
                elif it == "all_teeth_stl":
                    for jaw, (j, _) in segs.items():
                        teeth += [r.fdi for r in j.regions]
            for fdi in sorted(set(teeth)):
                jaw = case_service.jaw_of_fdi(fdi)
                if jaw not in segs or not st.exists(tooth_key(segs[jaw][0].job_id, fdi)):
                    raise UserFacingError(f"tooth {fdi} was not segmented")
                name = f"teeth/tooth_{fdi}.stl"
                z.writestr(name, st.get(tooth_key(segs[jaw][0].job_id, fdi)))
                files.append(name)
            if "labelled_ply" in items:
                for jaw, (j, scan) in segs.items():
                    name = f"labelled_{jaw}.ply"
                    z.writestr(name, labelled_ply(scan, j, tmp))
                    files.append(name)
            results = {}
            for m in ("gumline", "margin", "contacts", "insertion", "undercut", "report"):
                jm = latest.get((m, None))
                if jm and jm.status in ("succeeded", "failed"):
                    results[m] = st.get_json_or_none(job_result_key(jm.job_id))
            # Stored results are exported unchanged; their *_mm fields hold native scan coordinates unless the
            # recorded unit evidence is declared or verified (then multiply by millimetres_per_native_unit).
            evidence = unit_labels.evidence(case, list(case.jobs))
            units_note = {"coordinates": "native scan units" if unit_labels.scale(evidence) is None else "mm via recorded scale",
                          "evidence": evidence,
                          "legacy_mm_fields": "Fields named *_mm, *_mm2 and lengths in reason texts are native scan "
                                              "coordinates; they are millimetres only after multiplying by "
                                              "millimetres_per_native_unit (squared for areas) when evidence is declared or verified."}
            if "analysis_json" in items:
                analysis = {"segmentation": {jaw: st.get_json_or_none(seg_key(j.job_id, "summary.json"))
                                             for jaw, (j, _) in segs.items()},
                            "units": units_note,
                            "modules": {k: v for k, v in results.items() if k != "report"}}
                z.writestr("analysis.json", json.dumps(analysis, indent=1, default=str))
                files.append("analysis.json")
            if "report_html" in items:
                rep = results.get("report")
                if not rep or "files" not in rep.get("values", {}):
                    raise UserFacingError("no report has been generated yet")
                z.writestr("report.html", st.get(rep["values"]["files"]["html"]))
                files.append("report.html")
            ins = (results.get("insertion") or {}).get("values", {}).get("direction")
            seg_any = next(iter(segs.values()))[0]
            meta = {"case_number": case.case_number, "jaws": sorted(segs), "target_fdi": case.target_fdi,
                    "teeth_fdi": sorted(set(teeth)), "material": case.material, "shade": case.shade,
                    "restoration": case.restoration, "insertion_direction": ins,
                    "model_version": seg_any.model_version, "label_variant": "clean",
                    "units": units_note,
                    "coordinate_frame": "original scan", "files": files, "disclaimer": DISCLAIMER}
            z.writestr("metadata.json", json.dumps(meta, indent=1))
        design = max(case.designs, key=lambda d: d.version) if case.designs else None
        if design is None:  # export_file needs a design (ERD); version 1 without margin
            design = Design(case_id=case.case_id, version=1, status="designed")
            db.add(design)
            db.flush()
        exp = ExportFile(design_id=design.design_id)
        db.add(exp)
        db.flush()
        zip_key, meta_key = f"exports/{exp.export_id}/bundle.zip", f"exports/{exp.export_id}/metadata.json"
        st.put(zip_key, buf.getvalue(), "application/zip")
        st.put_json(meta_key, meta)
        exp.stl_key, exp.metadata_key = zip_key, meta_key
        first = metering_service.record_once(db, case.lab_id, case.case_id)
        audit_service.record(db, lab_id=case.lab_id, case_id=case.case_id, entity_id=exp.export_id,
                             entity_type="export", action=f"Export created ({', '.join(items)})")
        st.put_json(job_result_key(job.job_id), {"status": "measured", "values": {
            "export_id": str(exp.export_id), "files": files, "usage_recorded": first}})
        job_queue.set_status(db, job, "succeeded")
        case_service.refresh_status(db, case)
        db.commit()
