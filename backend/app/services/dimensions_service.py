"""Pin each dimensions job to its scan, segmentation, tooth and analysis options."""
from dental_ai.analysis.dimensions import ALGORITHM_VERSION

from ..domain.models import Case, Job
from ..gateways.storage import get_storage, job_result_key
from ..schemas.dimensions import DimensionInputs
from . import case_service, job_queue

MODULE = "dimensions"


def target_segmentation(case: Case, jobs: list[Job]):
    if case.target_fdi is None:
        return None, None
    jaw = case_service.jaw_of_fdi(case.target_fdi)
    scan = next((s for s in case.scans if s.jaw == jaw), None)
    return (scan, case_service.latest_by_key(jobs).get(("segmentation", str(scan.scan_id)))) if scan else (None, None)


def inputs(job: Job) -> dict:
    return job_queue.params(job).get("dimension_inputs", {})


def create(db, case: Case, options: dict, *, scan=None, segmentation=None) -> Job | None:
    jobs = job_queue.latest(db, case.case_id)
    if scan is None or segmentation is None:
        scan, segmentation = target_segmentation(case, jobs)
    if segmentation is None:
        return None
    # The latest preferences for this scan follow its geometry across tooth selections and reruns.
    previous = next((p for job in jobs if job.type == MODULE and (p := inputs(job)).get("scan_id") == str(scan.scan_id)), {})
    selected = DimensionInputs(case_id=str(case.case_id), scan_id=str(scan.scan_id), target_fdi=case.target_fdi,
                               segmentation_run_id=str(segmentation.job_id), algorithm_version=ALGORITHM_VERSION,
                               label_variant=options.get("labels", previous.get("label_variant", "clean")),
                               units=options.get("unit_evidence", previous.get("units", {})))
    return job_queue.create(db, case.case_id, MODULE, {"dimension_inputs": selected.model_dump(),
                                                      "deferred": segmentation.status != "succeeded"},
                            model_version=segmentation.model_version)


def matches(case: Case, jobs: list[Job], data: dict, *, ready: bool = True) -> bool:
    scan, segmentation = target_segmentation(case, jobs)
    return bool(scan and segmentation and (not ready or segmentation.status == "succeeded")
                and data.get("case_id") == str(case.case_id)
                and data.get("scan_id") == str(scan.scan_id)
                and data.get("target_fdi") == case.target_fdi
                and data.get("segmentation_run_id") == str(segmentation.job_id)
                and data.get("algorithm_version") == ALGORITHM_VERSION)


def current(case: Case, jobs: list[Job]):
    job = max((j for j in jobs if j.type == MODULE), key=lambda j: j.job_id, default=None)
    if job and matches(case, jobs, inputs(job), ready=False):
        return job
    return None


def result_for(job: Job | None) -> dict | None:
    if job is None or job.status not in ("succeeded", "failed"):
        return None
    result = get_storage().get_json_or_none(job_result_key(job.job_id))
    return result if result and result.get("inputs") == inputs(job) else None


def after_segmentation(db, case: Case, segmentation: Job) -> list[Job]:
    jobs = job_queue.latest(db, case.case_id)
    scan, latest = target_segmentation(case, jobs)
    if latest is None or latest.job_id != segmentation.job_id:
        return []
    previous = next((job for job in jobs if job.type == MODULE
                     and (p := inputs(job)).get("scan_id") == str(scan.scan_id)
                     and p.get("target_fdi") == case.target_fdi), None)
    if previous is None:
        return []
    if inputs(previous).get("segmentation_run_id") == str(segmentation.job_id):
        job = previous if previous.status == "queued" and job_queue.params(previous).get("deferred") else None
    else:
        job = create(db, case, {}, scan=scan, segmentation=segmentation)
    return [job, job_queue.create(db, case.case_id, "report", {"target_fdi": case.target_fdi})] if job else []
