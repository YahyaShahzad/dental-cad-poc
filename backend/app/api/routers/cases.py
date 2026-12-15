"""CaseController: create/list/get cases, scans, target confirmation, segmentation outputs, tooth meshes."""
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.session import get_db
from ...domain.models import Case, User
from ...gateways.storage import get_storage, scan_metadata_key, seg_key, tooth_key
from ...schemas.dimensions import AnalysisOptions
from ...services import analysis_service, audit_service, case_service, dimensions_service, job_queue
from ...services.case_service import IncomingFile
from ..deps import lab_user, load_case

router = APIRouter(prefix="/cases", tags=["cases"])


@router.post("", status_code=201)
def create_case(target_fdi: int = Form(...), restoration: str = Form("single_crown"), material: str = Form(...),
                shade: str = Form(...),
                # API spec names the fields files[] / jaws[] (what the frontend sends); plain files / jaws also accepted.
                files_br: list[UploadFile] | None = File(None, alias="files[]"),
                files_plain: list[UploadFile] | None = File(None, alias="files"),
                jaws_br: list[str] | None = Form(None, alias="jaws[]"),
                jaws_plain: list[str] | None = Form(None, alias="jaws"),
                db: Session = Depends(get_db), user: User = Depends(lab_user)):
    files = (files_br or []) + (files_plain or [])
    jaws = (jaws_br or []) + (jaws_plain or [])
    if not files:
        raise case_service.CaseError("Add one or two scan files.", "files")
    if len(jaws) != len(files):
        raise case_service.CaseError("Choose the jaw for each file.", "jaws")
    incoming = [IncomingFile(f.filename or "scan", f.file, j.strip().lower()) for f, j in zip(files, jaws)]
    case, jobs = case_service.create(db, user, incoming, target_fdi, restoration, material, shade)
    db.commit()
    for j in jobs:
        job_queue.enqueue(j)
    db.refresh(case)
    return case_service.detail(db, case)


@router.get("")
def list_cases(status: str | None = None, limit: int = 50, db: Session = Depends(get_db),
               user: User = Depends(lab_user)):
    q = select(Case).where(Case.lab_id == user.lab_id).order_by(Case.created_at.desc()).limit(min(limit, 200))
    rows = [case_service.summary(c) for c in db.scalars(q)]
    if status:
        rows = [r for r in rows if r["status"] == status]
    rows.sort(key=lambda r: r["updated_at"], reverse=True)
    return rows


@router.get("/{case_id}")
def get_case(case_id: str, db: Session = Depends(get_db), user: User = Depends(lab_user)):
    return case_service.detail(db, load_case(case_id, db, user))


class TargetBody(BaseModel):
    target_fdi: int
    confirmed: bool = True
    run_analysis: bool = True
    options: AnalysisOptions | None = None


@router.post("/{case_id}/target")
def confirm_target(case_id: str, body: TargetBody, db: Session = Depends(get_db), user: User = Depends(lab_user)):
    case = load_case(case_id, db, user)
    case = case_service.lock_case(db, case.case_id)
    changed = case_service.set_target(db, user, case, body.target_fdi)
    jobs = []
    if body.confirmed and body.run_analysis:
        options = body.options.model_dump(exclude_unset=True) if body.options else {}
        scan, seg = dimensions_service.target_segmentation(case, list(case.jobs))
        if seg and seg.status == "succeeded":
            jobs = analysis_service.start(db, case, user, options=options)
        elif seg and seg.status in ("queued", "running"):
            dimensions_service.create(db, case, options, scan=scan, segmentation=seg)
    db.commit()
    analysis_service.enqueue(jobs)
    db.refresh(case)
    return {"changed": changed, "jobs": [case_service.job_summary(j) for j in jobs],
            "case": case_service.detail(db, case)}


@router.post("/{case_id}/stop")
def stop_case(case_id: str, db: Session = Depends(get_db), user: User = Depends(lab_user)):
    """Stops the case's queued and running jobs (segmentation and analysis). They can be retried afterwards."""
    case = load_case(case_id, db, user)
    case = case_service.lock_case(db, case.case_id)
    stopped = job_queue.stop_case(db, case.case_id)
    if not stopped:
        raise HTTPException(409, "Nothing is running or queued for this case.")
    audit_service.record(db, lab_id=case.lab_id, case_id=case.case_id, entity_id=case.case_id, entity_type="case",
                         user=user, action=f"Stopped by the user ({', '.join(sorted({j.type for j in stopped}))})")
    db.flush()
    db.refresh(case)
    case_service.refresh_status(db, case)
    db.commit()
    return {"stopped": [case_service.job_summary(j) for j in stopped], "case": case_service.detail(db, case)}


@router.get("/{case_id}/scans/{scan_id}")
def get_scan(case_id: str, scan_id: str, db: Session = Depends(get_db), user: User = Depends(lab_user)):
    case = load_case(case_id, db, user)
    scan = next((s for s in case.scans if str(s.scan_id) == scan_id), None)
    if not scan:
        raise HTTPException(404, "Scan not found.")
    st = get_storage()
    return {"scan_id": str(scan.scan_id), "jaw": scan.jaw, "format": scan.format, "size_bytes": scan.size_bytes,
            "original_name": scan.original_name,
            "metadata": st.get_json_or_none(scan_metadata_key(case.case_id, scan.scan_id)),
            "download_url": st.signed_url(scan.file_key, scan.original_name)}


def _seg_job(case: Case, scan_id: str | None):
    latest = case_service.latest_by_key(list(case.jobs))
    cands = [(sid, j) for (t, sid), j in latest.items() if t == "segmentation" and j.status == "succeeded"]
    if scan_id:
        cands = [(sid, j) for sid, j in cands if sid == scan_id]
    if not cands:
        raise HTTPException(404, "No finished segmentation for this scan yet.")
    return cands[0]


@router.get("/{case_id}/segmentation")
def get_segmentation(case_id: str, scan_id: str | None = None, db: Session = Depends(get_db),
                     user: User = Depends(lab_user)):
    case = load_case(case_id, db, user)
    sid, job = _seg_job(case, scan_id)
    st = get_storage()
    summary = st.get_json_or_none(seg_key(job.job_id, "summary.json")) or {}
    scan = next(s for s in case.scans if str(s.scan_id) == sid)
    mesh_key = seg_key(job.job_id, "mesh.stl")
    urls = {"mesh": st.signed_url(mesh_key if st.exists(mesh_key) else scan.file_key)}
    for name, fname in (("labels_raw", "labels_raw.u8"), ("labels", "labels.u8"),
                        ("confidence", "confidence.f16"), ("excluded", "excluded.bitmask")):
        urls[name] = st.signed_url(seg_key(job.job_id, fname))
    return {"job_id": str(job.job_id), "scan_id": sid, "jaw": scan.jaw, "model_version": job.model_version,
            "seed": summary.get("seed"), "orientation": summary.get("orientation"),
            "flags": summary.get("flags"), "face_count": summary.get("faces_original"),
            "steps_applied": summary.get("steps_applied"), "seconds": summary.get("seconds"),
            "segmentation_mode": summary.get("segmentation_mode", "reference"),
            "urls": urls, "teeth": summary.get("teeth", [])}


@router.get("/{case_id}/teeth/{fdi}/mesh")
def get_tooth_mesh(case_id: str, fdi: int, db: Session = Depends(get_db), user: User = Depends(lab_user)):
    case = load_case(case_id, db, user)
    jaw = case_service.jaw_of_fdi(fdi) if case_service.valid_fdi(fdi) else None
    scan = next((s for s in case.scans if s.jaw == jaw), None)
    if not scan:
        raise HTTPException(404, "No scan for that tooth.")
    _, job = _seg_job(case, str(scan.scan_id))
    key = tooth_key(job.job_id, fdi)
    if not get_storage().exists(key):
        raise HTTPException(404, f"Tooth {fdi} was not segmented.")
    return RedirectResponse(get_storage().signed_url(key, f"case{case.case_number}_tooth{fdi}.stl"), 302)
