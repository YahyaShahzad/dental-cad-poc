"""PipelineWorker (ARCH.png): all I/O around ai_engine (MinIO, DB status, audit, notifications).

ai_engine stays pure: it gets arrays / file paths and returns arrays / dicts (ARCHITECTURE §3).
"""
import hashlib
import logging
import os
import tempfile
import time
import traceback
import uuid
from contextlib import contextmanager
from functools import lru_cache

import numpy as np
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db.session import session_factory
from ..domain.models import Case, Job, Scan, ToothRegion
from ..gateways.storage import get_storage, scan_metadata_key, seg_key, tooth_key
from ..services import analysis_service, audit_service, case_service, dimensions_service, job_queue, notification_service

log = logging.getLogger(__name__)
EXPECTED_PASSES = 61  # 48 orientation candidates + 12 fine-tuning steps + 1 final pass


class UserFacingError(Exception):
    """Message is shown to the user as the job's error / case status reason."""


@contextmanager
def session():
    with session_factory()() as s:
        yield s


def _job(db: Session, job_id: str) -> Job:
    job = db.get(Job, uuid.UUID(job_id))
    if job is None:
        raise LookupError(f"job {job_id} not found")
    return job


def progress_key(job_id) -> str:
    return f"jobs/{job_id}/progress.json"


def write_progress(job_id, stage: str, fraction: float | None = None, detail: str | None = None) -> None:
    try:
        get_storage().put_json(progress_key(job_id), {"stage": stage, "fraction": fraction, "detail": detail,
                                                      "at": time.time()})
    except Exception:  # progress is best effort
        log.warning("could not write progress for %s", job_id)


class JobStopped(Exception):
    """The user stopped the case (POST /cases/{id}/stop): the job row is already 'cancelled'."""


def stop_requested(job_id) -> bool:
    try:
        with session() as db:
            return job_queue.is_cancelled(db, uuid.UUID(str(job_id)))
    except Exception:  # a database hiccup must not kill a running segmentation
        log.warning("could not check whether job %s was stopped", job_id)
        return False


def check_stop(job_id) -> None:
    if stop_requested(job_id):
        raise JobStopped(job_queue.STOPPED_BY_USER)


def fail(job_id: str, message: str) -> None:
    with session() as db:
        job = _job(db, job_id)
        job_queue.set_status(db, job, "failed", message)
        case_service.refresh_status(db, job.case)
        db.commit()


def _scan_for(db: Session, job: Job) -> Scan:
    sid = job_queue.params(job).get("scan_id")
    scan = db.get(Scan, uuid.UUID(sid)) if sid else None
    if scan is None or scan.case_id != job.case_id:
        raise UserFacingError("the scan for this job no longer exists")
    return scan


def _download_scan(scan: Scan, folder: str) -> str:
    path = os.path.join(folder, f"scan.{scan.format}")
    get_storage().download(scan.file_key, path)
    return path


# ---------------------------------------------------------------- inspect (cpu queue)

def inspect_scan(job_id: str) -> bool:
    """Parse the mesh, write metadata.json, reject unusable files. Returns True when segmentation may run."""
    from dental_ai.io import load_scan
    with session() as db:
        job = _job(db, job_id)
        if job.status != "queued":
            return False  # idempotency: already handled
        scan = _scan_for(db, job)
        case_id, scan_id, original_name = scan.case_id, scan.scan_id, scan.original_name
        with tempfile.TemporaryDirectory() as tmp:
            try:
                loaded = load_scan(_download_scan(scan, tmp))
            except Exception as e:
                log.info("scan %s unreadable: %s", scan_id, e)
                raise UserFacingError(f"the scan file could not be read as a mesh ({e})") from e
        meta = loaded.metadata | {"original_name": original_name, "jaw": scan.jaw}
        get_storage().put_json(scan_metadata_key(case_id, scan_id), meta)
        if meta["units_check"] != "ok":
            raise UserFacingError(
                f"scan size {max(meta['extents_mm']):.1f} does not look like millimetres "
                f"({meta['units_check'].replace('_', ' ')})")
        if meta["faces"] < 1000:
            raise UserFacingError(f"the scan has only {meta['faces']} triangles; a dental arch scan needs more")
    write_progress(job_id, "waiting_for_gpu", 0.0, "Queued: waiting for a GPU worker")
    return True


# ---------------------------------------------------------------- segmentation (gpu queue)

@lru_cache
def get_model():
    """Loaded once per worker process. Verifies epoch 35 / step 21104 / SHA-256 (refuses anything else)."""
    from dental_ai.checkpoint import load_checkpoint
    from dental_ai.segmentation import DilatedToothSegNet
    s = get_settings()
    device = None if s.torch_device == "auto" else s.torch_device
    return DilatedToothSegNet(load_checkpoint(s.model_checkpoint, device=device, expected_sha256=s.model_sha256),
                              mode=s.segmentation_mode)


# Per-face arrays added 2026-12-15 (docs/SEGMENTATION_TRANSFER.md). Written when the result carries them; an older
# remote GPU bundle returns only the four historical arrays.
EXTRA_ARRAYS = {"labels_clean.u8": ("labels_clean", np.uint8), "labels_baseline.u8": ("labels_baseline", np.uint8),
                "probs16.f16": ("probs16", np.float16), "transfer_src.i32": ("transfer_src", np.int32),
                "transfer_dist.f32": ("transfer_dist", np.float32), "margin.f16": ("margin", np.float16)}


def _labels_files(res) -> dict[str, bytes]:
    files = {"labels_raw.u8": res.labels_raw.astype(np.uint8).tobytes(),
             "labels.u8": res.labels.astype(np.uint8).tobytes(),
             "confidence.f16": res.confidence.astype(np.float16).tobytes(),
             "excluded.bitmask": np.packbits(res.excluded.astype(bool), bitorder="little").tobytes()}
    for name, (attr, dtype) in EXTRA_ARRAYS.items():
        value = getattr(res, attr, None)
        if value is not None:
            files[name] = np.ascontiguousarray(value, dtype=dtype).tobytes()
    return files


def segmentation_summary(res, device: str) -> dict:
    s = res.summary
    base = s["base_removal"]
    teeth = [{"fdi": t["fdi"], "class": t["cls"], "face_count": t["faces"], "confidence": t["mean_conf"],
              "size_mm": t["size_mm"],
              "status": "measured" if t["mean_conf"] >= case_service.TOOTH_CONFIDENCE_MIN else "low_confidence"}
             for t in res.teeth]
    return {
        "model_version": s["model_version"], "seed": s["seed"], "jaw": s["jaw"], "device": device,
        "segmentation_mode": s.get("segmentation_mode", "reference"),
        "faces_original": s["original_faces"], "faces_sha256": s["faces_sha256"],
        "faces_simplified": s["simplified_faces"],
        "orientation": {k: s["orientation"][k] for k in ("candidate", "confidence", "matrix", "forced",
                                                         "fine_tuning_steps", "top_candidates")},
        "flags": {"base_removed": bool(base["applied"]), "base_faces_removed": int(base.get("faces_removed", 0)),
                  "flat_base_ratio": base.get("flat_base_ratio"), "postprocess": s["options"]["postprocess"],
                  "min_faces": s["options"]["min_faces"], "low": s["options"]["low"],
                  "smooth": s["options"]["smooth"], "split_incisors": s["options"]["split_incisors"],
                  "swap": s["options"]["swap"]},
        "steps_applied": s["steps_applied"], "teeth_raw_16k": s["teeth_raw_16k"],
        "excluded_faces": int(res.excluded.sum()),
        "label_encoding": {"labels": "uint8 class per original face (0 = gum); clean-up + boundary refinement when "
                                     "steps_applied lists it",
                           "labels_raw": "uint8 argmax transferred to the original faces, no clean-up",
                           "labels_clean": "uint8 clean-up steps without boundary refinement",
                           "labels_baseline": "uint8 historical nearest-centroid transfer + clean-up (comparison)",
                           "probs16": "float16 (simplified faces x 17) model probabilities",
                           "transfer_src": "int32 source simplified triangle per original face (-1 = excluded)",
                           "transfer_dist": "float32 closest-point distance in native units (NaN = excluded)",
                           "margin": "float16 top-1 minus top-2 probability per original face",
                           "confidence": "float16 per original face", "excluded": "packbits little-endian"},
        "transfer": s.get("transfer"), "refinement": s.get("refinement"),
        "teeth": teeth, "forward_passes": s["forward_passes"], "seconds": s["seconds"],
        "segmentation_backend": s.get("segmentation_backend", "local"),
        **({"remote": s["remote"]} if "remote" in s else {}),
    }


def _run_remote(job_id: str, loaded, jaw: str):
    """Segments on the remote GPU server. Returns None when the job should run locally instead (fallback)."""
    from . import remote_segmentation as rs
    s = get_settings()
    try:
        write_progress(job_id, "connecting_gpu", 0.0, "Sending the scan to the remote GPU")
        client = rs.client()
        h = client.health()
        log.info("job %s: remote GPU %s (%s)", job_id, h.get("gpu"), client.url)
        res = client.segment(loaded.V, loaded.F, jaw, on_progress=lambda status, n: write_progress(
            job_id, "segmenting", min(n / EXPECTED_PASSES, 0.99),
            "waiting for the remote GPU" if status == "queued" else
            f"remote GPU: model pass {n} of about {EXPECTED_PASSES}"), should_stop=lambda: stop_requested(job_id))
        return res
    except rs.RemoteStopped as e:
        raise JobStopped(str(e)) from e
    except rs.RemoteUnavailable as e:
        if s.remote_seg_fallback == "local":
            log.warning("job %s: remote GPU unavailable (%s); segmenting on this machine", job_id, e)
            write_progress(job_id, "loading_model", 0.0, f"Remote GPU unavailable, using this computer: {e}"[:200])
            return None
        raise UserFacingError(f"the remote GPU is not available: {e}") from e


def segment(job_id: str) -> None:
    from dental_ai.extraction import tooth_mesh
    from dental_ai.io import load_scan
    from dental_ai.pipeline import Options, run_segmentation
    st = get_storage()
    with session() as db:
        job = _job(db, job_id)
        if job.status != "queued":
            return
        scan = _scan_for(db, job)
        if not job_queue.set_status(db, job, "running"):
            db.commit()
            return
        case_service.refresh_status(db, job.case)
        db.commit()
        jaw, scan_format = scan.jaw, scan.format
        with tempfile.TemporaryDirectory() as tmp:
            scan_path = _download_scan(scan, tmp)
            loaded = load_scan(scan_path)
            with open(scan_path, "rb") as source_scan:
                scan_sha256 = hashlib.file_digest(source_scan, "sha256").hexdigest()
            res = _run_remote(job_id, loaded, jaw) if get_settings().segmentation_backend == "remote" else None
            if res is None:
                check_stop(job_id)
                write_progress(job_id, "loading_model", 0.0)
                model = get_model()
                start = model.forward_passes  # the counter is per worker process; report passes of this job only

                def on_pass(n):
                    write_progress(job_id, "segmenting", min((n - start) / EXPECTED_PASSES, 0.99),
                                   f"model pass {n - start} of about {EXPECTED_PASSES}")
                    check_stop(job_id)  # Stop button: ends the run at the next model pass
                model.on_pass = on_pass
                try:
                    res = run_segmentation(loaded, jaw, model, Options())
                finally:
                    model.on_pass = None
                res.model_version, res.device = model.version, model.model.device
                res.summary["segmentation_backend"] = "local"
            check_stop(job_id)
            job.model_version = res.model_version
            db.commit()
            write_progress(job_id, "saving", 0.99)
            artifacts = _labels_files(res)
            for name, data in artifacts.items():
                st.put(seg_key(job.job_id, name), data)
            # mesh with exactly the face order of labels.u8 (the viewer colours faces by index)
            import trimesh
            mesh_bytes = trimesh.Trimesh(loaded.V, loaded.F, process=False).export(file_type="stl")
            st.put(seg_key(job.job_id, "mesh.stl"), mesh_bytes, "model/stl")
            summary = segmentation_summary(res, res.device)
            summary["source_integrity"] = {
                "scan_id": str(scan.scan_id), "segmentation_run_id": str(job.job_id), "scan_sha256": scan_sha256,
                "artifact_sha256": {name: hashlib.sha256(data).hexdigest() for name, data in artifacts.items()},
            }
            st.put_json(seg_key(job.job_id, "summary.json"), summary)
            for t in res.teeth:
                path = os.path.join(tmp, f"{t['fdi']}.stl")
                tooth_mesh(loaded.V, loaded.F, res.labels, t["cls"]).export(path)
                with open(path, "rb") as f:
                    st.put(tooth_key(job.job_id, t["fdi"]), f, "model/stl")
        for t in summary["teeth"]:
            db.add(ToothRegion(job_id=job.job_id, fdi=t["fdi"], face_count=t["face_count"],
                               confidence=float(t["confidence"])))
        if not job_queue.set_status(db, job, "succeeded"):  # stopped while the results were being saved
            db.rollback()
            return
        db.flush()
        case: Case = job.case
        db.refresh(case)
        case_service.refresh_status(db, case)
        found = {t["fdi"] for t in summary["teeth"]}
        audit_service.record(db, lab_id=case.lab_id, case_id=case.case_id, entity_id=job.job_id,
                             entity_type="job",
                             action=f"Segmentation completed ({jaw}, {len(found)} teeth)")
        target = "" if case.target_fdi is None or case_service.jaw_of_fdi(case.target_fdi) != jaw else (
            f"; tooth {case.target_fdi} matched" if case.target_fdi in found else
            f"; tooth {case.target_fdi} not found, please check")
        notification_service.notify_lab(db, case.lab_id,
                                        f"Case #{case.case_number}: {jaw} scan segmented{target}.")
        db.commit()
    write_progress(job_id, "done", 1.0)
    # Segment completion is durable even if automatic analysis cannot be dispatched.
    try:
        with session() as db:
            finished = _job(db, job_id)
            case = case_service.lock_case(db, finished.case_id)
            followup = dimensions_service.after_segmentation(db, case, finished)
            db.commit()
            analysis_service.enqueue(followup)
    except Exception:
        log.exception("Could not schedule dimensions after segmentation %s", job_id)


def run_job(fn, job_id: str):
    """Runs a pipeline step; any exception marks the job failed with a readable reason."""
    try:
        return fn(job_id)
    except JobStopped as e:
        if stop_requested(job_id):
            log.info("job %s stopped by the user", job_id)
        else:  # e.g. the remote server cancelled it on its own
            fail(job_id, str(e))
    except UserFacingError as e:
        fail(job_id, str(e))
    except Exception as e:  # unexpected: keep the traceback in the log, a short reason in the job
        log.error("job %s failed:\n%s", job_id, traceback.format_exc())
        fail(job_id, f"internal error: {type(e).__name__}: {e}"[:500])
    return None


class PipelineWorker:
    """PipelineWorker «control» of the class diagram: run, resume, runExport, fail.

    Celery tasks (pipeline/tasks.py) call these steps; the stages themselves are the ai_engine classes
    (Preprocessor, DilatedToothSegNet, FdiNumbering, MarginDetector, InsertionDirectionFinder, UndercutAnalyzer,
    StlExporter) and, outside the POC, dental_ai.crown_design.CrownDesigner."""

    @property
    def model_version(self) -> str:
        return get_model().version

    @staticmethod
    def run(job_id: str):
        """Segmentation of one scan (parse + metadata, then the model)."""
        if run_job(inspect_scan, job_id):
            return run_job(segment, job_id)
        return None

    @staticmethod
    def resume(job_ids: list[str]) -> None:
        """After the target tooth is confirmed: margin, contacts, insertion, undercut, dimensions, report."""
        from . import analysis_worker
        analysis_worker.run_chain(job_ids)

    @staticmethod
    def run_export(job_id: str):
        from . import export_worker
        return run_job(export_worker.run, job_id)

    @staticmethod
    def fail(job_id: str, reason: str) -> None:
        fail(job_id, reason)
