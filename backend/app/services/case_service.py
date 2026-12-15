"""CaseService: file validation, case creation, target confirmation, status derivation, case views."""
import os
import uuid
from dataclasses import dataclass
from typing import BinaryIO

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.models import AuditEntry, Case, Job, Lab, Scan, ToothRegion, User
from ..domain.models.base import JAWS, MATERIALS, RESTORATIONS, SHADES
from ..gateways.storage import get_storage, scan_key, scan_metadata_key
from . import audit_service, job_queue, quota_service

FORMATS = ("stl", "ply", "obj")
FIRST_CASE_NUMBER = 1001
TOOTH_CONFIDENCE_MIN = 0.80  # ANALYSIS_METHODS.md §1 [A], to tune on validation scans
ANALYSIS_TYPES = ("gumline", "margin", "contacts", "insertion", "undercut", "dimensions", "report")


class CaseError(Exception):
    """Validation error shown to the user (422), with a field name for the form."""

    def __init__(self, message: str, field: str | None = None, code: str = "validation_error", status: int = 422):
        super().__init__(message)
        self.field, self.code, self.status = field, code, status


# ---------- FDI helpers (same tables as ai_engine/dental_ai/fdi.py; the API image has no ai_engine) ----------

def valid_fdi(n: int) -> bool:
    return n // 10 in (1, 2, 3, 4) and 1 <= n % 10 <= 8


def jaw_of_fdi(n: int) -> str:
    return "upper" if n // 10 in (1, 2) else "lower"


# ---------- validateFile ----------

@dataclass
class IncomingFile:
    name: str
    fileobj: BinaryIO
    jaw: str


def _size(f: BinaryIO) -> int:
    pos = f.tell()
    f.seek(0, os.SEEK_END)
    n = f.tell()
    f.seek(pos)
    return n


def validate_file(f: IncomingFile) -> tuple[str, int]:
    """Cheap synchronous checks (ARCHITECTURE §6 step 2): extension, size, header. Mesh parsing is in the worker."""
    ext = f.name.rsplit(".", 1)[-1].lower() if "." in f.name else ""
    if ext not in FORMATS:
        raise CaseError(f"{f.name}: unsupported file type. Use STL, PLY or OBJ.", "files")
    size = _size(f.fileobj)
    limit = get_settings().max_upload_bytes
    if size == 0:
        raise CaseError(f"{f.name}: the file is empty.", "files")
    if size > limit:
        raise CaseError(f"{f.name}: larger than {limit // (1024 * 1024)} MB.", "files")
    f.fileobj.seek(0)
    head = f.fileobj.read(65536)
    f.fileobj.seek(0)
    ok = True
    if ext == "stl":
        if size >= 84 and not head.lstrip().lower().startswith(b"solid"):
            n = int.from_bytes(head[80:84], "little")
            ok = 84 + 50 * n == size
        elif head.lstrip().lower().startswith(b"solid"):
            ok = b"facet" in head or size < 200
        else:
            ok = False
    elif ext == "ply":
        ok = head.startswith(b"ply")
    elif ext == "obj":
        ok = any(line.startswith(b"v ") for line in head.splitlines())
    if not ok:
        raise CaseError(f"{f.name}: the file does not look like a valid {ext.upper()} mesh.", "files")
    if f.jaw not in JAWS:
        raise CaseError(f"{f.name}: choose the jaw (upper or lower).", "jaws")
    return ext, size


# ---------- create ----------

def _next_case_number(db: Session, lab_id) -> int:
    db.execute(select(Lab.lab_id).where(Lab.lab_id == lab_id).with_for_update())  # serialise per lab
    top = db.scalar(select(func.max(Case.case_number)).where(Case.lab_id == lab_id))
    return (top + 1) if top else FIRST_CASE_NUMBER


def create(db: Session, user: User, files: list[IncomingFile], target_fdi: int, restoration: str, material: str,
           shade: str) -> tuple[Case, list[Job]]:
    if not 1 <= len(files) <= 2:
        raise CaseError("Upload one or two scans (one per jaw).", "files")
    if len({f.jaw for f in files}) != len(files):
        raise CaseError("Two scans must be one upper and one lower jaw.", "jaws")
    if restoration not in RESTORATIONS:
        raise CaseError("Choose a restoration type.", "restoration")
    if material not in MATERIALS:
        raise CaseError("Choose a material.", "material")
    if shade not in SHADES:
        raise CaseError("Choose a shade.", "shade")
    if not valid_fdi(target_fdi):
        raise CaseError("Choose a valid FDI tooth number.", "target_fdi")
    if jaw_of_fdi(target_fdi) not in {f.jaw for f in files}:
        raise CaseError(f"Tooth {target_fdi} is in the {jaw_of_fdi(target_fdi)} jaw; upload that jaw's scan.",
                        "target_fdi")
    checked = [(f, *validate_file(f)) for f in files]
    if not quota_service.check(db, user.lab_id):
        raise CaseError("Your plan allowance is used up.", None, "quota_exceeded", 402)

    case = Case(lab_id=user.lab_id, created_by=user.user_id, target_fdi=target_fdi, restoration=restoration,
                material=material, shade=shade, status="queued", case_number=_next_case_number(db, user.lab_id))
    db.add(case)
    db.flush()
    storage = get_storage()
    jobs = []
    for f, ext, size in checked:
        scan = Scan(case_id=case.case_id, jaw=f.jaw, format=ext, size_bytes=size,
                    original_name=os.path.basename(f.name)[:255], file_key="")
        db.add(scan)
        db.flush()
        scan.file_key = scan_key(case.case_id, scan.scan_id, ext)
        storage.put(scan.file_key, f.fileobj)
        jobs.append(job_queue.create(db, case.case_id, "segmentation", {"scan_id": str(scan.scan_id)}))
    audit_service.record(db, lab_id=user.lab_id, user=user, case_id=case.case_id, entity_id=case.case_id,
                         entity_type="case", action=f"Case #{case.case_number} created")
    return case, jobs


# ---------- target confirmation ----------

def lock_case(db: Session, case_id) -> Case:
    return db.get(Case, case_id, with_for_update=True, populate_existing=True)


def set_target(db: Session, user: User, case: Case, target_fdi: int) -> bool:
    if not valid_fdi(target_fdi):
        raise CaseError("Choose a valid FDI tooth number.", "target_fdi")
    if jaw_of_fdi(target_fdi) not in {s.jaw for s in case.scans}:
        raise CaseError(f"Tooth {target_fdi} is not in an uploaded jaw.", "target_fdi")
    changed = target_fdi != case.target_fdi
    case.target_fdi = target_fdi
    action = f"Target tooth override → {target_fdi}" if changed else f"Target tooth {target_fdi} confirmed"
    audit_service.record(db, lab_id=case.lab_id, user=user, case_id=case.case_id, entity_id=case.case_id,
                         entity_type="case", action=action)
    return changed


# ---------- status derivation (ARCHITECTURE §7) ----------

def latest_by_key(jobs: list[Job]) -> dict[tuple[str, str | None], Job]:
    """Latest job per (type, scan_id). Jobs come newest first; scan_id read from params (segmentation only)."""
    out: dict[tuple[str, str | None], Job] = {}
    for j in sorted(jobs, key=lambda j: j.job_id, reverse=True):
        key = (j.type, _scan_of(j))
        out.setdefault(key, j)
    return out


_SCAN_CACHE: dict[uuid.UUID, str | None] = {}


def _scan_of(job: Job) -> str | None:
    if job.type != "segmentation":
        return None
    if job.job_id not in _SCAN_CACHE:
        _SCAN_CACHE[job.job_id] = job_queue.params(job).get("scan_id")
    return _SCAN_CACHE[job.job_id]


def derive_status(case: Case, jobs: list[Job]) -> tuple[str, str | None]:
    """Returns (status, reason). Segmentation or margin failure fails the case (the prototype shows
    "Failed – margin not found"); other module failures are shown on the module only."""
    latest = latest_by_key(jobs)
    seg = [j for (t, _), j in latest.items() if t == "segmentation"]
    if any(j.type == "export" and j.status == "succeeded" for j in jobs):
        return "exported", None
    for j in seg:
        if j.status == "failed":
            return "failed", j.error or "segmentation failed"
        if j.status == "cancelled":  # stopped by the user: shown as failed with the Retry action
            return "failed", j.error or "segmentation stopped"
    margin = latest.get(("margin", None))
    if margin and margin.status == "failed":
        return "failed", margin.error or "margin not found"
    if margin and margin.status == "cancelled":
        return "failed", margin.error or "margin detection stopped"
    active = [j for j in latest.values() if j.status in ("queued", "running")]
    if seg and all(j.status == "succeeded" for j in seg):
        return ("processing", None) if any(j.status == "running" for j in active) else ("ready_for_review", None)
    if any(j.status == "running" for j in active):
        return "processing", None
    return "queued", None


def job_state(case: Case, jobs: list[Job], confirmed: bool) -> str:
    """Job state machine of the Milestone 2 diagrams, derived for the case's whole pipeline (see base.JOB_STATE):
    QUEUED, PROCESSING, AWAITING_TOOTH_CONFIRMATION (segmented, target tooth not yet confirmed), DESIGNED
    (analysis made a design version), EXPORTED, FAILED."""
    status, _ = derive_status(case, jobs)
    if status == "exported":
        return "EXPORTED"
    if status == "failed":
        return "FAILED"
    if status == "queued":
        return "QUEUED"
    if status == "processing":
        segmented = [j for (t, _), j in latest_by_key(jobs).items() if t == "segmentation"]
        if segmented and all(j.status == "succeeded" for j in segmented) and not confirmed:
            return "AWAITING_TOOTH_CONFIRMATION"
        return "PROCESSING"
    if not confirmed or not case.designs:
        return "AWAITING_TOOTH_CONFIRMATION"
    return "DESIGNED"


def refresh_status(db: Session, case: Case) -> tuple[str, str | None]:
    status, reason = derive_status(case, list(case.jobs))
    case.status = status
    return status, reason


# ---------- views ----------

def job_summary(j: Job) -> dict:
    out = {"job_id": str(j.job_id), "type": j.type, "status": j.status, "model_version": j.model_version,
           "started_at": j.started_at, "finished_at": j.finished_at, "error": j.error,
           "scan_id": _scan_of(j), "progress": None}
    if j.status in ("queued", "running") and j.type == "segmentation":
        out["progress"] = get_storage().get_json_or_none(f"jobs/{j.job_id}/progress.json")
    if j.type == "dimensions":
        out["scan_id"] = job_queue.params(j).get("dimension_inputs", {}).get("scan_id")
    return out


def updated_at(case: Case):
    times = [case.created_at] + [t for j in case.jobs for t in (j.started_at, j.finished_at) if t]
    return max(times)


def summary(case: Case) -> dict:
    status, reason = derive_status(case, list(case.jobs))
    latest = latest_by_key(list(case.jobs))
    failed = [j for j in latest.values() if j.status == "failed" or (
        j.status == "cancelled" and j.type in ("segmentation", "margin"))]
    failed.sort(key=lambda j: j.type != "segmentation")  # retry segmentation first: analysis needs it
    action = "open" if status in ("ready_for_review", "dentist_approval", "exported") else (
        "retry" if status == "failed" else None)
    return {"case_id": str(case.case_id), "case_number": case.case_number, "target_fdi": case.target_fdi,
            "material": case.material, "restoration": case.restoration, "shade": case.shade, "status": status,
            "status_reason": reason, "created_at": case.created_at, "updated_at": updated_at(case),
            "action": action, "retry_job_id": str(failed[0].job_id) if action == "retry" and failed else None,
            "can_stop": any(j.status in job_queue.ACTIVE for j in case.jobs)}


def detail(db: Session, case: Case) -> dict:
    from . import dimensions_service

    storage = get_storage()
    out = summary(case)
    latest = latest_by_key(list(case.jobs))
    scans = []
    for s in case.scans:
        meta = storage.get_json_or_none(scan_metadata_key(case.case_id, s.scan_id))
        scans.append({"scan_id": str(s.scan_id), "jaw": s.jaw, "format": s.format, "size_bytes": s.size_bytes,
                      "original_name": s.original_name, "metadata": meta,
                      "download_url": storage.signed_url(s.file_key)})
    jobs = {}
    dimension_job = dimensions_service.current(case, list(case.jobs))
    for (t, scan_id), j in latest.items():
        if t == "segmentation":
            jobs.setdefault("segmentation_by_scan", {})[scan_id] = job_summary(j)
            prev = jobs.get("segmentation")
            if prev is None or str(j.job_id) > prev["job_id"]:
                jobs["segmentation"] = job_summary(j)
        elif t != dimensions_service.MODULE or j == dimension_job:
            jobs[t] = job_summary(j)
    teeth = []
    for (t, scan_id), j in latest.items():
        if t != "segmentation" or j.status != "succeeded":
            continue
        jaw = next((s.jaw for s in case.scans if str(s.scan_id) == scan_id), None)
        for r in sorted(j.regions, key=lambda r: r.fdi):
            teeth.append({"fdi": r.fdi, "face_count": r.face_count, "confidence": round(r.confidence, 4),
                          "status": "measured" if r.confidence >= TOOTH_CONFIDENCE_MIN else "low_confidence",
                          "jaw": jaw, "scan_id": scan_id, "job_id": str(j.job_id)})
    found = {t["fdi"] for t in teeth}
    confirmed = any(j.type in ANALYSIS_TYPES for j in case.jobs) or db.scalar(
        select(func.count()).select_from(AuditEntry).where(
            AuditEntry.case_id == case.case_id, AuditEntry.action.like("Target tooth%"))) > 0
    out.update(scans=scans, jobs=jobs, teeth=teeth, target_confirmed=bool(confirmed),
               job_state=job_state(case, list(case.jobs), bool(confirmed)),
               target_match={"matched": case.target_fdi in found, "fdi": case.target_fdi} if teeth else None,
               latest_design=_design_view(case))
    return out


def _design_view(case: Case) -> dict | None:
    if not case.designs:
        return None
    d = max(case.designs, key=lambda d: d.version)
    return {"design_id": str(d.design_id), "version": d.version, "status": d.status,
            "parent_id": str(d.parent_id) if d.parent_id else None, "created_at": d.created_at}


def regions_for(db: Session, job: Job) -> list[ToothRegion]:
    return list(job.regions)


def matches(case: Case, regions: list[ToothRegion]) -> bool:
    """FdiNumbering.matches as used by the case: is the ordered target tooth among the numbered regions?"""
    return case.target_fdi is not None and any(r.fdi == case.target_fdi for r in regions)


class CaseService:
    """CaseService «control» of the class diagram (validateFile, create, setTarget)."""
    validate_file = staticmethod(validate_file)
    create = staticmethod(create)
    set_target = staticmethod(set_target)
    detail = staticmethod(detail)
    refresh_status = staticmethod(refresh_status)
