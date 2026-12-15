"""AuthController: login, logout, me."""
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.session import get_db
from ...domain.models import User
from ...services import auth_service
from ..deps import current_user

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginBody(BaseModel):
    email: str
    password: str


def user_view(u: User) -> dict:
    return {"user_id": str(u.user_id), "display_name": u.display_name, "email": u.email, "role": u.role,
            "lab_id": str(u.lab_id), "active": u.active, "status": u.status}


@router.post("/login")
def login(body: LoginBody, response: Response, db: Session = Depends(get_db)):
    user = auth_service.login(db, body.email, body.password)
    if not user:
        raise HTTPException(401, "Email or password is incorrect.")
    response.set_cookie(auth_service.COOKIE, auth_service.issue_token(user), httponly=True, samesite="lax",
                        max_age=int(auth_service.TTL.total_seconds()), path="/")
    return {"user": user_view(user)}


@router.post("/logout", status_code=204)
def logout(response: Response):
    response.delete_cookie(auth_service.COOKIE, path="/")
    response.status_code = 204
    return response


@router.get("/me")
def me(user: User = Depends(current_user)):
    return user_view(user)
