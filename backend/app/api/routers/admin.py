"""AdminController: lab users and roles (minimal real), audit log (real, read-only).

Class diagram operations: listAudit, assignRole, removeUser (real); inviteUser, resendInvitation,
cancelInvitation (InvitationService, not part of the POC: 501). In the POC users are added directly with a
password (create_user)."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...db.session import get_db
from ...domain.models import Case, User
from ...services import audit_service, auth_service, invitation_service
from ...services.auth_service import ASSIGNABLE, ROLE_LABEL
from ...services.passwords import hash_password
from ..deps import _uuid, lab_admin
from .auth import user_view

router = APIRouter(prefix="/admin", tags=["admin"])


class NewUser(BaseModel):
    email: str
    display_name: str
    role: str = "lab_technician"
    password: str


class RolePatch(BaseModel):
    role: str


class InviteBody(BaseModel):
    email: str
    role: str = "lab_technician"


@router.get("/users")
def list_users(db: Session = Depends(get_db), admin: User = Depends(lab_admin)):
    q = select(User).where(User.lab_id == admin.lab_id, User.active.is_(True),
                         User.status == "active").order_by(User.display_name)
    return [user_view(u) | {"is_self": u.user_id == admin.user_id} for u in db.scalars(q)]


@router.post("/users", status_code=201)
def create_user(body: NewUser, db: Session = Depends(get_db), admin: User = Depends(lab_admin)):
    if body.role not in ASSIGNABLE:
        raise HTTPException(422, "Role must be Technician or Lab Admin.")
    if "@" not in body.email or len(body.password) < 8:
        raise HTTPException(422, "Enter an e-mail address and a password of at least 8 characters.")
    u = User(lab_id=admin.lab_id, email=body.email.strip().lower(), display_name=body.display_name.strip(),
             role=body.role, active=True, status="active", password_hash=hash_password(body.password))
    db.add(u)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A user with this e-mail already exists.")
    audit_service.record(db, lab_id=admin.lab_id, user=admin, entity_type="user", entity_id=u.user_id,
                         action=f"User {u.display_name or u.email} added as {_role_label(u.role)}")
    db.commit()
    return user_view(u)


def _own_user(db: Session, admin: User, user_id: str) -> User:
    u = db.get(User, _uuid(user_id))
    if not u or u.lab_id != admin.lab_id or not u.active or u.status != "active":
        raise HTTPException(404, "User not found.")
    return u


def _role_label(role: str) -> str:
    return ROLE_LABEL.get(role, role)


@router.patch("/users/{user_id}")
def assign_role(user_id: str, body: RolePatch, db: Session = Depends(get_db), admin: User = Depends(lab_admin)):
    u = _own_user(db, admin, user_id)
    if auth_service.set_role(db, admin, u, body.role):
        db.commit()
    return user_view(u)


@router.delete("/users/{user_id}", status_code=204)
def remove_user(user_id: str, db: Session = Depends(get_db), admin: User = Depends(lab_admin)):
    u = _own_user(db, admin, user_id)
    auth_service.remove_user(db, admin, u)
    db.commit()


@router.post("/invitations", status_code=201)
def invite_user(body: InviteBody, db: Session = Depends(get_db), admin: User = Depends(lab_admin)):
    invitation_service.invite(db, admin, body.email, body.role)


@router.post("/invitations/{invitation_id}/resend")
def resend_invitation(invitation_id: str, db: Session = Depends(get_db), admin: User = Depends(lab_admin)):
    invitation_service.resend(db, admin, invitation_id)


@router.delete("/invitations/{invitation_id}", status_code=204)
def cancel_invitation(invitation_id: str, db: Session = Depends(get_db), admin: User = Depends(lab_admin)):
    invitation_service.cancel(db, admin, invitation_id)


@router.get("/audit")
def list_audit(case_id: str | None = None, user_id: str | None = None, day: date | None = None,
               limit: int = 100, db: Session = Depends(get_db), admin: User = Depends(lab_admin)):
    return audit_service.list_entries(db, admin.lab_id, case_id=_uuid(case_id) if case_id else None,
                                      user_id=_uuid(user_id) if user_id else None, day=day, limit=limit)


@router.get("/audit/filters")
def audit_filters(db: Session = Depends(get_db), admin: User = Depends(lab_admin)):
    cases = db.execute(select(Case.case_id, Case.case_number).where(Case.lab_id == admin.lab_id)
                       .order_by(Case.case_number.desc())).all()
    users = db.execute(select(User.user_id, User.display_name).where(User.lab_id == admin.lab_id)
                       .order_by(User.display_name)).all()
    return {"cases": [{"case_id": str(c), "case_number": n} for c, n in cases],
            "users": [{"user_id": str(u), "display_name": d} for u, d in users]}
