"""InvitationController (UC20 Accept invitation): not part of the POC, structure only (InvitationService raises
-> 501)."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.session import get_db
from ...services import invitation_service

router = APIRouter(prefix="/invitations", tags=["invitations (not in POC)"])


class Acceptance(BaseModel):
    id_token: str


@router.post("/{token}/accept")
def accept_invitation(token: str, body: Acceptance, db: Session = Depends(get_db)):
    invitation_service.accept(db, token, body.id_token)
