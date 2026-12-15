"""AnalysisController (➕, ARCHITECTURE §8): start the analysis chain, read the latest result per module."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.session import get_db
from ...domain.models import User
from ...gateways.storage import get_storage, job_result_key
from ...schemas.dimensions import AnalysisOptions, DimensionsAnalysis
from ...services import analysis_service, case_service, dimensions_service, unit_labels
from ..deps import lab_user, load_case
from .jobs import sign_files

router = APIRouter(prefix="/cases", tags=["analysis"])


class AnalysisBody(BaseModel):
    modules: list[str] | None = None
    options: AnalysisOptions | None = None


@router.post("/{case_id}/analysis", status_code=202)
def start_analysis(case_id: str, body: AnalysisBody | None = None, db: Session = Depends(get_db),
                   user: User = Depends(lab_user)):
    case = load_case(case_id, db, user)
    case = case_service.lock_case(db, case.case_id)
    body = body or AnalysisBody()
    bad = set(body.modules or []) - set(analysis_service.ORDER)
    if bad:
        raise HTTPException(422, f"Unknown modules: {', '.join(sorted(bad))}")
    opts = body.options.model_dump(exclude_unset=True) if body.options else {}
    d = opts.get("insertion_direction")
    if d is not None and (not isinstance(d, list) or len(d) != 3):
        raise HTTPException(422, "options.insertion_direction must be [x, y, z].")
    _, seg = dimensions_service.target_segmentation(case, list(case.jobs))
    if seg is None or seg.status != "succeeded":
        raise HTTPException(409, "Segmentation has not finished for the selected tooth's scan.")
    jobs = analysis_service.start(db, case, user, body.modules, opts)
    db.commit()
    analysis_service.enqueue(jobs)
    return {"jobs": [case_service.job_summary(j) for j in jobs]}


@router.get("/{case_id}/analysis")
def get_analysis(case_id: str, db: Session = Depends(get_db), user: User = Depends(lab_user)):
    case = load_case(case_id, db, user)
    jobs = list(case.jobs)
    latest = case_service.latest_by_key(jobs)
    st = get_storage()
    units = unit_labels.evidence(case, jobs)
    out = {}
    for m in analysis_service.ORDER:
        if m == dimensions_service.MODULE:
            out[m] = _dimensions(case, jobs)
            continue
        j = latest.get((m, None))
        if not j:
            out[m] = None
            continue
        res = st.get_json_or_none(job_result_key(j.job_id)) if j.status in ("succeeded", "failed") else None
        res = unit_labels.display(res, units) if m != "report" else res
        out[m] = {"job": case_service.job_summary(j), "result": sign_files(res) if res else None}
    # a margin edit is stored as a new design version, not as a margin job: show the newest design's margin
    # when that design is a user edit (a later detection run creates a newer, unedited design)
    designs = [d for d in case.designs if d.margin_key]
    if out.get("margin") and designs:
        d = max(designs, key=lambda d: d.version)
        edited = st.get_json_or_none(d.margin_key)
        if edited and edited.get("values", {}).get("edited_by_user"):
            out["margin"]["result"] = sign_files(unit_labels.display(edited, units))
    return out


def _dimensions(case, jobs):
    job = dimensions_service.current(case, jobs)
    if job is None:
        return None
    return {"job": case_service.job_summary(job), "result": dimensions_service.result_for(job)}


@router.get("/{case_id}/analysis/dimensions", response_model=DimensionsAnalysis | None)
def get_dimensions(case_id: str, db: Session = Depends(get_db), user: User = Depends(lab_user)):
    case = load_case(case_id, db, user)
    return _dimensions(case, list(case.jobs))
