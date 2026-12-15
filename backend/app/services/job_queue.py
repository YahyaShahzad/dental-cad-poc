"""JobQueue (class diagram: enqueue, resume, retry, find, setStatus): job rows + Celery dispatch.

The ERD `job` table has no parameter column, so each job's parameters (scan_id, target FDI, options) are stored
as `jobs/{job_id}/params.json` in MinIO. Celery messages carry only the job id (ARCHITECTURE §9).
"""
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.models import Job
from ..gateways.storage import get_storage, job_params_key

# Task names; routing in worker/celery_app.py ('pipeline.segment' -> gpu queue, everything else -> cpu)
TASK_FOR_TYPE = {
    "segmentation": "pipeline.inspect_scan",  # cpu: parse mesh + metadata.json, then chains pipeline.segment (gpu)
    "gumline": "analysis.run_chain", "margin": "analysis.run_chain", "contacts": "analysis.run_chain",
    "insertion": "analysis.run_chain", "undercut": "analysis.run_chain", "report": "analysis.run_chain",
    "dimensions": "analysis.run_chain",
    "export": "export.run",
}


def _send(task: str, payload) -> None:
    """payload: a job id (str) or a list of job ids (analysis chain)."""
    from ..pipeline.celery_app import celery_app
    celery_app.send_task(task, args=[payload])


dispatcher = _send  # tests replace this


def create(db: Session, case_id, type_: str, params: dict | None = None, model_version: str | None = None) -> Job:
    job = Job(case_id=case_id, type=type_, status="queued", model_version=model_version)
    db.add(job)
    db.flush()
    get_storage().put_json(job_params_key(job.job_id), {"type": type_, **(params or {})})
    return job


def enqueue(job: Job) -> None:
    """Call after the transaction that created the job has committed."""
    task = TASK_FOR_TYPE[job.type]
    dispatcher(task, [str(job.job_id)] if task == "analysis.run_chain" else str(job.job_id))


def params(job: Job) -> dict:
    return get_storage().get_json_or_none(job_params_key(job.job_id)) or {}


STOPPED_BY_USER = "Stopped by the user"
ACTIVE = ("queued", "running")


def set_status(db: Session, job: Job, status: str, error: str | None = None) -> bool:
    """Returns False, and changes nothing, when the job was cancelled (stopped by the user) in the database: a worker
    that finishes or fails afterwards must not overwrite the stop. The row is locked until the caller commits."""
    if status != "cancelled" and job.job_id is not None:
        with db.no_autoflush:
            current = db.execute(select(Job.status).where(Job.job_id == job.job_id).with_for_update()).scalar()
        if current == "cancelled":
            job.status = "cancelled"
            return False
    now = datetime.now(UTC)
    if status == "running":
        job.started_at = now
        job.error = None
    if status in ("succeeded", "failed", "cancelled"):
        job.finished_at = now
        if job.started_at is None:
            job.started_at = now
    job.status = status
    if error is not None:
        job.error = error[:2000]
    return True


def is_cancelled(db: Session, job_id) -> bool:
    """Reads the committed status (the in-memory row can be stale: sessions keep objects after commit)."""
    return db.execute(select(Job.status).where(Job.job_id == job_id)).scalar() == "cancelled"


def stop_case(db: Session, case_id) -> list[Job]:
    """Cancels every queued or running job of a case. Workers see the cancelled status and stop: queued jobs are
    skipped, local segmentation stops at its next model pass, remote segmentation asks the GPU server to drop the job,
    and a step that finishes anyway cannot overwrite the status (set_status). Results already stored are kept."""
    jobs = list(db.scalars(select(Job).where(Job.case_id == case_id, Job.status.in_(ACTIVE))
                           .with_for_update().execution_options(populate_existing=True)))
    for j in jobs:
        set_status(db, j, "cancelled", STOPPED_BY_USER)
    return jobs


def retry(db: Session, job: Job) -> Job:
    """Creates a new job row with the same parameters; the old row stays for audit (ARCHITECTURE §7)."""
    p = params(job)
    p.pop("type", None)
    p["retry_of"] = str(job.job_id)
    return create(db, job.case_id, job.type, p, model_version=None)


def latest(db: Session, case_id, type_: str | None = None) -> list[Job]:
    q = select(Job).where(Job.case_id == case_id)
    if type_:
        q = q.where(Job.type == type_)
    return list(db.scalars(q.order_by(Job.job_id.desc())))  # ids are UUIDv7: newest first


def find(db: Session, job_id) -> Job | None:
    """JobQueue.find (UC04, UC08, UC10)."""
    return db.get(Job, job_id)


def resume(db: Session, case, user, options: dict | None = None) -> list[Job]:
    """JobQueue.resume (UC04): after the target tooth is confirmed, continue the pipeline from "Detect margin line".

    The POC keeps one job row per module, so resuming creates the analysis jobs for the confirmed tooth (or, while
    segmentation is still running, a deferred dimensions job). Call `enqueue_all` after the commit."""
    from . import analysis_service, dimensions_service
    options = options or {}
    scan, seg = dimensions_service.target_segmentation(case, list(case.jobs))
    if seg and seg.status == "succeeded":
        return analysis_service.start(db, case, user, options=options)
    if seg and seg.status in ACTIVE:
        dimensions_service.create(db, case, options, scan=scan, segmentation=seg)
    return []


def enqueue_all(jobs: list[Job]) -> None:
    """Dispatch jobs made by `resume` (one analysis chain)."""
    from . import analysis_service
    analysis_service.enqueue(jobs)


class JobQueue:
    """JobQueue «control» of the class diagram."""
    enqueue = staticmethod(enqueue)
    resume = staticmethod(resume)
    retry = staticmethod(retry)
    find = staticmethod(find)
    set_status = staticmethod(set_status)
