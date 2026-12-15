"""PlatformController (UC16, UC17, UC18): labs, tooth templates, material rules.

Reads of templates and material rules return seeded data; every write and the lab operations are not part of the
POC (501, LabService)."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.session import get_db
from ...domain.models import MaterialRule, ToothTemplate, User
from ...not_in_poc import not_in_poc
from ...services import lab_service
from ..deps import platform_admin

router = APIRouter(prefix="/platform", tags=["platform"])


@router.get("/labs")
def list_labs(db: Session = Depends(get_db), _: User = Depends(platform_admin)):
    return lab_service.list_labs(db)


@router.post("/labs/{lab_id}/suspend")
def suspend_lab(lab_id: str, db: Session = Depends(get_db), _: User = Depends(platform_admin)):
    lab_service.suspend(db, lab_id)


@router.post("/labs/{lab_id}/reactivate")
def reactivate_lab(lab_id: str, db: Session = Depends(get_db), _: User = Depends(platform_admin)):
    lab_service.reactivate(db, lab_id)


@router.post("/labs")
def create_lab(_: User = Depends(platform_admin)):
    not_in_poc("Lab management")


@router.get("/material-rules")
def material_rules(db: Session = Depends(get_db), _: User = Depends(platform_admin)):
    return [{"rule_id": str(r.rule_id), "material": r.material, "min_thickness": r.min_thickness,
             "cement_gap": None, "contact_tolerance": None, "source": "datasheet (placeholder)"}
            for r in db.scalars(select(MaterialRule).order_by(MaterialRule.material))]


@router.get("/templates")
def templates(db: Session = Depends(get_db), _: User = Depends(platform_admin)):
    return [{"template_id": str(t.template_id), "fdi": t.fdi, "mesh_key": t.mesh_key}
            for t in db.scalars(select(ToothTemplate).order_by(ToothTemplate.fdi))]


@router.put("/material-rules")
def save_material_rule(_: User = Depends(platform_admin)):
    not_in_poc("Editing material rules")


@router.post("/templates")
def save_template(_: User = Depends(platform_admin)):
    not_in_poc("Uploading tooth templates")
