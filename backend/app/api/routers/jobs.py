"""JobController: job status, retry, result; notifications."""
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ...db.session import get_db
from ...domain.models import Notification, User
from ...gateways.storage import get_storage, job_result_key
from ...services import case_service, dimensions_service, job_queue, notification_service
from ..deps import current_user, lab_user, load_job

router = APIRouter(tags=["jobs"])


@router.get("/jobs/{job_id}")
def get_job(job_id: str, db: Session = Depends(get_db), user: User = Depends(lab_user)):
    job = load_job(job_id, db, user)
    out = case_service.job_summary(job)
    out["case_id"] = str(job.case_id)
    return out


@router.post("/jobs/{job_id}/retry", status_code=202)
def retry_job(job_id: str, db: Session = Depends(get_db), user: User = Depends(lab_user)):
    job = load_job(job_id, db, user)
    if job.status not in ("failed", "cancelled"):
        raise HTTPException(409, "Only failed or cancelled jobs can be retried.")
    if job.type in ("segmentation", dimensions_service.MODULE):
        case = case_service.lock_case(db, job.case_id)
        if job.type == dimensions_service.MODULE and dimensions_service.current(
                case, job_queue.latest(db, case.case_id)) != job:
            raise HTTPException(409, "Request analysis again for the current tooth and segmentation.")
    new = job_queue.retry(db, job)
    case_service.refresh_status(db, job.case)
    db.commit()
    job_queue.enqueue(new)
    return case_service.job_summary(new)


@router.get("/jobs/{job_id}/result")
def job_result(job_id: str, db: Session = Depends(get_db), user: User = Depends(lab_user)):
    job = load_job(job_id, db, user)
    res = (dimensions_service.result_for(job) if job.type == dimensions_service.MODULE
           else get_storage().get_json_or_none(job_result_key(job.job_id)))
    if res is None:
        raise HTTPException(404, "This job has no result yet.")
    return sign_files(res)


def sign_files(res: dict) -> dict:
    """Report results carry storage keys; the browser gets short-lived signed URLs instead."""
    files = (res.get("values") or {}).get("files")
    if isinstance(files, dict):
        st = get_storage()
        res["values"]["urls"] = {k: st.signed_url(v) for k, v in files.items()}
        for k, url in res["values"]["urls"].items():   # html_url, json_url, depth_field_url, ...
            res["values"][f"{k}_url"] = url
    return res


@router.get("/notifications")
def list_notifications(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return [{"notification_id": str(n.notification_id), "text": n.text, "read_at": n.read_at}
            for n in notification_service.list_for(db, user)]


@router.post("/notifications/{notification_id}/read", status_code=204)
def mark_read(notification_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    n = next((n for n in notification_service.list_for(db, user, 500) if str(n.notification_id) == notification_id),
             None)
    if not n:
        raise HTTPException(404, "Notification not found.")
    if n.read_at is None:
        n.read_at = datetime.now(UTC)
        db.commit()
