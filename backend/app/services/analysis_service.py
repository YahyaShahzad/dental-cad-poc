"""Analysis chain for the target tooth (ARCHITECTURE §7).

One job row per module. The modules run in this order in one Celery task on the cpu queue:
gumline -> margin -> contacts -> insertion -> undercut -> report.
A failed module marks only itself failed; later modules run with what succeeded (they report 'unavailable'
for missing inputs), and the report always runs last."""
from sqlalchemy.orm import Session

from ..domain.models import Case, Job, User
from . import dimensions_service, job_queue

ORDER = ("gumline", "margin", "contacts", "insertion", "undercut", "dimensions", "report")


def start(db: Session, case: Case, user: User | None, modules=None, options: dict | None = None) -> list[Job]:
    modules = [m for m in ORDER if m in (modules or ORDER)]
    if "report" not in modules:
        modules.append("report")
    params = {"target_fdi": case.target_fdi, "options": options or {},
              "requested_by": str(user.user_id) if user else None}
    jobs = []
    for m in modules:
        job = (dimensions_service.create(db, case, options or {}) if m == dimensions_service.MODULE
               else job_queue.create(db, case.case_id, m, params))
        if job is not None:
            jobs.append(job)
    return jobs


def enqueue(jobs: list[Job]) -> None:
    if jobs:
        job_queue.dispatcher("analysis.run_chain", [str(j.job_id) for j in jobs])
