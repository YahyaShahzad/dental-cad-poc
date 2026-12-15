"""Request dependencies: DB session, signed-in user, role checks, lab-scoped loaders."""
import uuid
from collections.abc import Callable

from fastapi import Cookie, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from ..db.session import get_db
from ..domain.models import Case, Design, Job, User
from ..services.auth_service import COOKIE, read_token

LAB_ROLES = ("lab_technician", "lab_admin")


def current_user(db: Session = Depends(get_db), session: str | None = Cookie(None, alias=COOKIE),
                 authorization: str | None = Header(None)) -> User:
    token = session
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:]
    uid = read_token(token) if token else None
    user = db.get(User, uid) if uid else None
    if not user or not user.can_sign_in:
        raise HTTPException(401, "Sign in to continue.")
    return user


def require_role(*roles: str) -> Callable[..., User]:
    def dep(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(403, "Your role cannot do this.")
        return user
    return dep


lab_user = require_role(*LAB_ROLES)
lab_admin = require_role("lab_admin")
platform_admin = require_role("platform_admin")


def _uuid(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise HTTPException(404, "Not found.")


def load_case(case_id: str, db: Session, user: User) -> Case:
    case = db.get(Case, _uuid(case_id))
    if not case or case.lab_id != user.lab_id:  # lab isolation: other labs' cases look like 404
        raise HTTPException(404, "Case not found.")
    return case


def load_job(job_id: str, db: Session, user: User) -> Job:
    job = db.get(Job, _uuid(job_id))
    if not job or job.case.lab_id != user.lab_id:
        raise HTTPException(404, "Job not found.")
    return job


def load_design(design_id: str, db: Session, user: User) -> Design:
    d = db.get(Design, _uuid(design_id))
    if not d or d.case.lab_id != user.lab_id:
        raise HTTPException(404, "Design not found.")
    return d
