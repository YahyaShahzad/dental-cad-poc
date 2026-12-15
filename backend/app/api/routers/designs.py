"""DesignController: getDesign, saveEdit (margin edit -> new design version), approve (dentist link, not part of the
POC: 501); crown edits are not part of the POC either."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.session import get_db
from ...domain.models import User
from ...gateways.storage import get_storage
from ..deps import lab_user, load_design

router = APIRouter(prefix="/designs", tags=["designs"])


def design_view(d, margin: dict | None) -> dict:
    return {"design_id": str(d.design_id), "case_id": str(d.case_id), "version": d.version, "status": d.status,
            "parent_id": str(d.parent_id) if d.parent_id else None, "created_at": d.created_at,
            "mesh_key": d.mesh_key, "margin": margin}


@router.get("/{design_id}")
def get_design(design_id: str, db: Session = Depends(get_db), user: User = Depends(lab_user)):
    d = load_design(design_id, db, user)
    return design_view(d, get_storage().get_json_or_none(d.margin_key) if d.margin_key else None)


class MarginEdit(BaseModel):
    control_points: list[list[float]]


@router.put("/{design_id}/margin", status_code=201)
def save_edit(design_id: str, body: MarginEdit, db: Session = Depends(get_db), user: User = Depends(lab_user)):
    from ...services import design_service
    d = load_design(design_id, db, user)
    if len(body.control_points) < 4 or any(len(p) != 3 for p in body.control_points):
        raise HTTPException(422, "A margin needs at least 4 control points, each [x, y, z].")
    new, margin, jobs = design_service.save_margin_edit(db, user, d, body.control_points)
    db.commit()
    from ...services import analysis_service
    analysis_service.enqueue(jobs)
    return design_view(new, margin) | {"jobs": [str(j.job_id) for j in jobs]}


@router.put("/{design_id}/crown")
def save_crown(design_id: str, _: User = Depends(lab_user)):
    raise HTTPException(501, "Crown design is not part of the POC.")


@router.post("/{design_id}/approve")
def approve(design_id: str, _: User = Depends(lab_user)):
    raise HTTPException(501, "Design approval (dentist link) is not part of the POC.")
