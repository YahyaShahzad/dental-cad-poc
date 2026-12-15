"""LabController (UC19 Register lab): not part of the POC, structure only (LabService raises -> 501)."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.session import get_db
from ...services import lab_service

router = APIRouter(prefix="/labs", tags=["labs (not in POC)"])


class Registration(BaseModel):
    lab_name: str
    admin_name: str
    email: str
    password: str


class Confirmation(BaseModel):
    token: str


@router.post("/register", status_code=201)
def register_lab(body: Registration, db: Session = Depends(get_db)):
    lab_service.register(db, body.lab_name, body.admin_name, body.email, body.password)


@router.post("/confirm")
def confirm_registration(body: Confirmation, db: Session = Depends(get_db)):
    lab_service.activate(db, body.token)
