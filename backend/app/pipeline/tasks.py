"""Celery tasks. Messages carry only job ids (ARCHITECTURE §9); everything else is read from DB / MinIO."""
from celery.exceptions import SoftTimeLimitExceeded

from ..config import get_settings
from . import pipeline_worker as pw
from .celery_app import celery_app

_s = get_settings()


@celery_app.task(name="pipeline.inspect_scan", acks_late=True)
def inspect_scan(job_id: str) -> None:
    """cpu queue: parse + metadata.json; on success hand the job to the gpu queue."""
    if pw.run_job(pw.inspect_scan, job_id):
        celery_app.send_task("pipeline.segment", args=[job_id])


@celery_app.task(name="pipeline.segment", acks_late=True, soft_time_limit=_s.segmentation_timeout_s)
def segment(job_id: str) -> None:
    """gpu queue only (decided 2026-12-09: no CPU fallback)."""
    try:
        pw.run_job(pw.segment, job_id)
    except SoftTimeLimitExceeded:
        pw.fail(job_id, f"segmentation took longer than {_s.segmentation_timeout_s // 60} minutes")


@celery_app.task(name="analysis.run_chain", acks_late=True, soft_time_limit=_s.analysis_timeout_s * 6)
def run_chain(job_ids: list[str]) -> None:
    from . import analysis_worker
    analysis_worker.run_chain(job_ids)


@celery_app.task(name="export.run", acks_late=True, soft_time_limit=_s.analysis_timeout_s)
def export(job_id: str) -> None:
    from . import export_worker
    pw.run_job(export_worker.run, job_id)
