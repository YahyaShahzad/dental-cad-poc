"""InvitationService «control» (UC14, UC20): invite lab users, resend, cancel, accept.

Not part of the POC: the Invitation entity and table exist (migration 0004) and follow the Invitation state
machine (pending -> accepted | cancelled | expired; resend keeps pending with a new expiry), but every operation
raises NotInPocError (501). In the POC a Lab Admin creates users directly with a password (POST /admin/users)."""
from ..not_in_poc import not_in_poc


def invite(db, admin, email: str, role: str):
    """UC14: new Invitation (pending) and User (invited); SignInService sends the invitation e-mail."""
    not_in_poc("Inviting users")


def resend(db, admin, invitation_id):
    """UC14: Invitation stays pending with a new expiry."""
    not_in_poc("Inviting users")


def cancel(db, admin, invitation_id):
    """UC14: Invitation pending -> cancelled, User invited -> removed."""
    not_in_poc("Inviting users")


def accept(db, token: str, id_token: str):
    """UC20: Invitation pending -> accepted, User invited -> active (identity checked by IdentityGateway)."""
    not_in_poc("Accepting invitations")


class InvitationService:
    invite = staticmethod(invite)
    resend = staticmethod(resend)
    cancel = staticmethod(cancel)
    accept = staticmethod(accept)
