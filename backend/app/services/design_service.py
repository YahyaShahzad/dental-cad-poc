"""Margin edits (DesignController.saveEdit, margin part): refit through the user's control points, validate,
store a new design version (parent = edited version), then re-run insertion, undercut and report.

Runs synchronously in the API (fast: one spline fit + snapping). Needs dental_ai's analysis package, which does
not import torch (the API image installs ai_engine without the model dependencies)."""
import io

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..domain.models import Design, Job, User
from ..gateways.storage import get_storage
from . import analysis_service, audit_service


def margin_key(design_id) -> str:
    return f"designs/{design_id}/margin.json"


def region_key(design_id) -> str:
    return f"designs/{design_id}/region.ply"


def save_margin_edit(db: Session, user: User, design: Design, control_points) -> tuple[Design, dict, list[Job]]:
    import trimesh
    from dental_ai.analysis import margin as margin_mod
    st = get_storage()
    old = st.get_json_or_none(design.margin_key) if design.margin_key else None
    if not old or not st.exists(region_key(design.design_id)):
        raise HTTPException(409, "This design has no detected margin to edit.")
    region = trimesh.load(io.BytesIO(st.get(region_key(design.design_id))), file_type="ply", process=False)
    v = old["values"]
    reference = v.get("candidates") or v.get("samples")
    res = margin_mod.refit(control_points, region, v["axis"], reference, inputs=old.get("inputs"))
    res["values"]["candidates"] = reference
    res["values"]["fdi"] = v.get("fdi")
    res["values"]["coverage"] = v.get("coverage")
    top = db.scalar(select(func.max(Design.version)).where(Design.case_id == design.case_id)) or 0
    new = Design(case_id=design.case_id, version=top + 1, status="designed", parent_id=design.design_id)
    db.add(new)
    db.flush()
    new.margin_key = margin_key(new.design_id)
    res["values"]["design_id"], res["values"]["version"] = str(new.design_id), new.version
    st.put_json(new.margin_key, res)
    st.copy(region_key(design.design_id), region_key(new.design_id))
    case = design.case
    audit_service.record(db, lab_id=case.lab_id, user=user, case_id=case.case_id, entity_id=new.design_id,
                         entity_type="design", action=f"Margin edited ({len(control_points)} points)")
    jobs = analysis_service.start(db, case, user, ["insertion", "undercut", "report"],
                                  {"design_id": str(new.design_id)})
    return new, res, jobs
