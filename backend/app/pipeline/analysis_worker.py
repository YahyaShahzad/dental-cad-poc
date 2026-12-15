"""Analysis chain for the target tooth (ARCHITECTURE §7): gumline -> margin -> contacts -> insertion -> undercut
-> report. One job row per module; a failed module marks only itself; the report runs last with what exists."""
import io
import logging
import os
import tempfile
import traceback
import uuid

import numpy as np
from sqlalchemy import func, select

from ..domain.models import Case, Design, Job, User
from ..gateways.storage import get_storage, job_result_key, seg_key
from ..services import audit_service, case_service, dimensions_service, job_queue, notification_service
from . import dimensions_worker
from .pipeline_worker import session

log = logging.getLogger(__name__)
MAX_POINTS_IN_RESULT = 3000


from ..services.design_service import margin_key as design_margin_key  # noqa: E402
from ..services.design_service import region_key as design_region_key  # noqa: E402


class Context:
    """Everything the modules share: the arch, the target tooth, previous results."""

    def __init__(self, case: Case, seg_job: Job, scan, labels_variant: str, tmp: str):
        from dental_ai.analysis.common import Arch
        from dental_ai.io import load_scan
        st = get_storage()
        path = os.path.join(tmp, f"scan.{scan.format}")
        st.download(scan.file_key, path)
        loaded = load_scan(path)
        name = "labels_raw.u8" if labels_variant == "raw" else "labels.u8"
        labels = np.frombuffer(st.get(seg_key(seg_job.job_id, name)), np.uint8).copy()
        conf = np.frombuffer(st.get(seg_key(seg_job.job_id, "confidence.f16")), np.float16).astype(np.float32)
        if len(labels) != len(loaded.F):
            raise RuntimeError("label count does not match the scan's faces")
        self.arch = Arch(loaded.V, loaded.F, labels, conf, scan.jaw)
        self.fdi = case.target_fdi
        self.inputs = {"segmentation_job_id": str(seg_job.job_id), "model_version": seg_job.model_version,
                       "labels": labels_variant, "scan_id": str(scan.scan_id), "jaw": scan.jaw,
                       "target_fdi": case.target_fdi}
        self.results: dict[str, dict] = {}
        self.margin_rg = None
        self.design: Design | None = None
        self.region_faces = None
        self.pending_files: dict[str, tuple[str, bytes]] = {}  # module output files, stored with the result


def _trim(values: dict) -> dict:
    """Keep result JSON reasonably small (very long point lists are subsampled for display)."""
    for k in ("candidates",):
        if k in values and len(values[k]) > MAX_POINTS_IN_RESULT:
            step = int(np.ceil(len(values[k]) / MAX_POINTS_IN_RESULT))
            values[k] = values[k][::step]
    return values


# ----------------------------------------------------------------------------------------------- modules

def run_gumline(ctx: Context, opts: dict) -> dict:
    from dental_ai.analysis import gumline
    return gumline.extract(ctx.arch, ctx.fdi, ctx.inputs)


def _gum_ids(ctx: Context):
    g = ctx.results.get("gumline")
    if not g or g["status"] == "unavailable":
        return None
    return np.concatenate([l["vertex_ids"] for l in g["values"]["loops"]])


def run_margin(ctx: Context, opts: dict) -> dict:
    from dental_ai.analysis import margin
    res, rg = margin.detect(ctx.arch, ctx.fdi, _gum_ids(ctx), inputs=ctx.inputs)
    ctx.margin_rg = rg
    if res["status"] != "unavailable":
        _trim(res["values"])
    return res


def run_contacts(ctx: Context, opts: dict) -> dict:
    from dental_ai.analysis import contacts
    return contacts.analyse(ctx.arch, ctx.fdi, ctx.inputs)


def _region(ctx: Context):
    """Target tooth surface; above the margin plane when a margin exists."""
    a = ctx.arch
    faces = a.faces_of(ctx.fdi)
    m = ctx.results.get("margin")
    used_gumline = not (m and m["status"] != "unavailable") or (m["values"].get("source") == "gum_line")
    if not used_gumline:
        S = np.asarray(m["values"]["samples"])
        axis = np.asarray(m["values"]["axis"])
        h = a.mesh.triangles_center[faces] @ axis
        faces = faces[h >= (S @ axis).min()]
    sub, vid = a.submesh(faces)
    ctx.region_faces = faces
    return sub, vid, used_gumline


def _axes(ctx: Context, sub):
    from dental_ai.analysis.common import long_axis, occlusal_axis
    occ = occlusal_axis(ctx.arch)
    return occ, long_axis(sub, occ)


def run_insertion(ctx: Context, opts: dict) -> dict:
    from dental_ai.analysis import insertion
    from dental_ai.analysis.common import unavailable
    if not ctx.arch.present(ctx.fdi):
        return unavailable(f"tooth {ctx.fdi} was not segmented", inputs=ctx.inputs)
    sub, _, used_gumline = _region(ctx)
    occ, la = _axes(ctx, sub)
    return insertion.find(sub, occ, la, ctx.inputs, used_gumline=used_gumline)


def run_undercut(ctx: Context, opts: dict) -> dict:
    from dental_ai.analysis import undercut
    from dental_ai.analysis.common import unavailable
    if not ctx.arch.present(ctx.fdi):
        return unavailable(f"tooth {ctx.fdi} was not segmented", inputs=ctx.inputs)
    sub, vid, _ = _region(ctx)
    if opts.get("insertion_direction"):
        d, src = np.asarray(opts["insertion_direction"], float), "user"
    elif ctx.results.get("insertion", {}).get("status") not in (None, "unavailable"):
        d, src = np.asarray(ctx.results["insertion"]["values"]["direction"]), "insertion"
    else:
        d, src = _axes(ctx, sub)[0], "occlusal_axis"
    res = undercut.analyse(sub, vid, d, ctx.inputs, source=src)
    # per-face depth on the whole target scan for the viewer colour map (NaN off the region)
    vdepth = np.zeros(len(ctx.arch.V), np.float32)
    df = res["values"]["depth_field"]
    vdepth[np.asarray(df["vertex_ids"], int)] = np.asarray(df["depth_mm"], np.float32)
    face_depth = np.full(len(ctx.arch.F), np.nan, np.float32)
    face_depth[ctx.region_faces] = vdepth[ctx.arch.F[ctx.region_faces]].mean(1)
    ctx.pending_files["depth_field"] = ("undercut_depth.f32", face_depth.tobytes())
    res["values"]["scan_id"] = ctx.inputs["scan_id"]
    res["values"]["depth_field_encoding"] = "float32 per original face of the target scan, NaN off the tooth"
    return res


def run_report(ctx: Context | None, opts: dict, *, case: Case, db, job: Job) -> dict:
    from ..services import report_service
    return report_service.build(db, case, job)


MODULES = {"gumline": run_gumline, "margin": run_margin, "contacts": run_contacts, "insertion": run_insertion,
           "undercut": run_undercut}


# ----------------------------------------------------------------------------------------------- chain

def _latest_seg(case: Case, jaw: str):
    scan = next((s for s in case.scans if s.jaw == jaw), None)
    if scan is None:
        return None, None
    latest = case_service.latest_by_key(list(case.jobs))
    j = latest.get(("segmentation", str(scan.scan_id)))
    return (j, scan) if j and j.status == "succeeded" else (None, scan)


def _previous_results(case: Case, exclude: set) -> dict:
    """Latest succeeded results of modules not in this chain (e.g. margin when only insertion is re-run)."""
    st = get_storage()
    out = {}
    latest = case_service.latest_by_key(list(case.jobs))
    for m in MODULES:
        j = latest.get((m, None))
        if m not in exclude and j and j.status in ("succeeded", "failed"):
            r = st.get_json_or_none(job_result_key(j.job_id))
            if r:
                out[m] = r
    return out


def _new_design(db, case: Case, margin_values: dict, region_mesh, user_id=None, parent=None) -> Design:
    top = db.scalar(select(func.max(Design.version)).where(Design.case_id == case.case_id)) or 0
    d = Design(case_id=case.case_id, version=top + 1, status="designed", parent_id=parent.design_id if parent else None)
    db.add(d)
    db.flush()
    st = get_storage()
    d.margin_key = design_margin_key(d.design_id)
    st.put_json(d.margin_key, margin_values)
    if region_mesh is not None:
        buf = io.BytesIO()
        region_mesh.export(buf, file_type="ply")
        st.put(design_region_key(d.design_id), buf.getvalue())
    elif parent is not None and st.exists(design_region_key(parent.design_id)):
        st.copy(design_region_key(parent.design_id), design_region_key(d.design_id))
    return d


def run_chain(job_ids: list[str]) -> None:
    st = get_storage()
    with session() as db:
        jobs = [db.get(Job, uuid.UUID(j)) for j in job_ids]
        jobs = [j for j in jobs if j is not None]
        if not jobs:
            return
        case: Case = jobs[0].case
        params = job_queue.params(jobs[0])
        opts = params.get("options") or {}
        labels_variant = opts.get("labels", "clean")
        seg, scan = _latest_seg(case, case_service.jaw_of_fdi(case.target_fdi))
        requested_by = params.get("requested_by")
        user = db.get(User, uuid.UUID(requested_by)) if requested_by else None
        with tempfile.TemporaryDirectory() as tmp:
            ctx = None
            setup_error = None
            if not any(j.type in MODULES for j in jobs):
                pass
            elif seg is None:
                setup_error = "segmentation of the target tooth's jaw has not finished"
            else:
                try:
                    ctx = Context(case, seg, scan, labels_variant, tmp)
                    ctx.results.update(_previous_results(case, {j.type for j in jobs}))
                    if opts.get("design_id"):  # re-run after a margin edit: use the edited margin
                        d = db.get(Design, uuid.UUID(opts["design_id"]))
                        if d is not None and d.case_id == case.case_id and d.margin_key:
                            ctx.results["margin"] = st.get_json(d.margin_key)
                            ctx.design = d
                except Exception as e:
                    log.error("analysis setup failed: %s", traceback.format_exc())
                    setup_error = f"could not load the segmented scan ({type(e).__name__}: {e})"
            for job in jobs:
                db.refresh(job)  # sessions keep objects after commit; the Stop button may have cancelled this job
                if job.status != "queued":
                    continue
                if job.type == dimensions_service.MODULE:
                    try:
                        dimensions_worker.run(db, job)
                    except Exception:
                        log.exception("Could not complete dimensions job %s", job.job_id)
                        db.rollback()
                        job_queue.set_status(db, job, "failed", "The dimensions result could not be processed or saved.")
                        case_service.refresh_status(db, case)
                        db.commit()
                    continue
                if not job_queue.set_status(db, job, "running"):  # stopped by the user while queued
                    db.commit()
                    continue
                case_service.refresh_status(db, case)
                db.commit()
                try:
                    if job.type == "report":
                        res = run_report(ctx, opts, case=case, db=db, job=job)
                    elif setup_error:
                        from dental_ai.analysis.common import unavailable
                        raise _ModuleFailed(setup_error, unavailable(setup_error))
                    else:
                        ctx.pending_files = {}
                        res = MODULES[job.type](ctx, opts)
                        for k, (fname, data) in ctx.pending_files.items():
                            key = f"jobs/{job.job_id}/{fname}"
                            st.put(key, data)
                            res["values"].setdefault("files", {})[k] = key
                        ctx.results[job.type] = res
                    st.put_json(job_result_key(job.job_id), res)
                    if job.type == "margin" and res["status"] == "unavailable":
                        raise _ModuleFailed(res["reason"] or "margin not found", res)
                    if job.type == "margin":
                        ctx.design = _new_design(db, case, res, ctx.margin_rg.region if ctx.margin_rg else None)
                        res["values"]["design_id"] = str(ctx.design.design_id)
                        res["values"]["version"] = ctx.design.version
                        st.put_json(job_result_key(job.job_id), res)
                        audit_service.record(db, lab_id=case.lab_id, case_id=case.case_id,
                                             entity_id=ctx.design.design_id, entity_type="design",
                                             action=f"Margin detected (dev. {res['values']['mean_deviation_mm']} mm)")
                    job_queue.set_status(db, job, "succeeded")
                except _ModuleFailed as e:
                    st.put_json(job_result_key(job.job_id), e.result)
                    job_queue.set_status(db, job, "failed", str(e))
                except Exception as e:
                    log.error("module %s failed:\n%s", job.type, traceback.format_exc())
                    job_queue.set_status(db, job, "failed", f"{job.type} failed: {type(e).__name__}: {e}"[:500])
                case_service.refresh_status(db, case)
                db.commit()
        failed = [j.type for j in jobs if j.status == "failed"]
        stopped = [j.type for j in jobs if j.status == "cancelled" and j.error == job_queue.STOPPED_BY_USER]
        audit_service.record(db, lab_id=case.lab_id, case_id=case.case_id, entity_type="case",
                             entity_id=case.case_id, user=None,
                             action="Analysis completed" + (f" ({', '.join(failed)} failed)" if failed else "")
                             + (f" ({', '.join(stopped)} stopped by the user)" if stopped else ""))
        notification_service.notify_lab(db, case.lab_id, f"Case #{case.case_number}: analysis of tooth "
                                        f"{case.target_fdi} " + ("stopped." if stopped else
                                                                 "finished with errors." if failed else "finished."))
        db.commit()


class _ModuleFailed(Exception):
    def __init__(self, message: str, result: dict):
        super().__init__(message)
        self.result = result
