"""AuthService: email + password login, JWT (HS256) in an httpOnly cookie, 12 h expiry."""
import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import jwt
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.models import User
from .passwords import hash_password, verify_password

COOKIE = "dcad_session"
TTL = timedelta(hours=12)


@lru_cache
def _dummy_hash() -> str:
    """Unknown e-mails still pay for one bcrypt check, so timing does not reveal which e-mails exist."""
    return hash_password("not-a-real-password")


def login(db: Session, email: str, password: str) -> User | None:
    user = db.scalar(select(User).where(func.lower(User.email) == email.strip().lower()))
    if not user:
        verify_password(password, _dummy_hash())
        return None
    if not user.can_sign_in or not verify_password(password, user.password_hash):
        return None
    return user


def issue_token(user: User) -> str:
    now = datetime.now(UTC)
    claims = {"sub": str(user.user_id), "lab": str(user.lab_id), "role": user.role,
              "iat": int(now.timestamp()), "exp": int((now + TTL).timestamp())}
    return jwt.encode(claims, get_settings().jwt_secret, algorithm="HS256")


def read_token(token: str) -> uuid.UUID | None:
    try:
        claims = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
        return uuid.UUID(claims["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


def authenticate(db: Session, email: str, password: str) -> User | None:
    """Class diagram name for `login` (the POC checks a local password; the diagram's identity provider is not
    part of the POC, see gateways/identity.py)."""
    return login(db, email, password)


ASSIGNABLE = ("lab_technician", "lab_admin")
ROLE_LABEL = {"lab_technician": "Technician", "lab_admin": "Lab Admin"}


def set_role(db: Session, admin: User, user: User, role: str) -> bool:
    """AuthService.setRole (UC15). Returns True when the role changed (and was audited)."""
    from fastapi import HTTPException

    from . import audit_service
    if role not in ASSIGNABLE:
        raise HTTPException(422, "Role must be Technician or Lab Admin.")
    if user.user_id == admin.user_id and role != "lab_admin":
        raise HTTPException(409, "You cannot remove your own admin role.")
    if user.role == role:
        return False
    user.role = role
    audit_service.record(db, lab_id=admin.lab_id, user=admin, entity_type="user", entity_id=user.user_id,
                         action=f"Role of {user.display_name or user.email} changed to {ROLE_LABEL.get(role, role)}")
    return True


def remove_user(db: Session, admin: User, user: User) -> None:
    """AuthService.removeUser (UC14): User state machine active -> removed."""
    from fastapi import HTTPException

    from . import audit_service
    if user.user_id == admin.user_id:
        raise HTTPException(409, "You cannot remove yourself.")
    user.remove()
    audit_service.record(db, lab_id=admin.lab_id, user=admin, entity_type="user", entity_id=user.user_id,
                         action=f"User {user.display_name or user.email} removed")


class AuthService:
    """AuthService «control» of the class diagram (authenticate, setRole, removeUser)."""
    authenticate = staticmethod(authenticate)
    set_role = staticmethod(set_role)
    remove_user = staticmethod(remove_user)
    issue_token = staticmethod(issue_token)
    read_token = staticmethod(read_token)
