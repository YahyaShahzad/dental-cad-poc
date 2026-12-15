"""AuditService (record, list): append-only audit trail (API_SPECIFICATION §10).

`action` holds the text shown in the audit log (e.g. "Target tooth override → 36"); `entity_type` the kind of
object. There is no update or delete path anywhere in the code."""
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.models import AuditEntry, Case, User

SYSTEM = "System"


def record(db: Session, *, lab_id, action: str, entity_type: str, user: User | None = None, case_id=None,
           entity_id=None, actor_label: str | None = None) -> AuditEntry:
    e = AuditEntry(lab_id=lab_id, user_id=user.user_id if user else None, action=action, entity_type=entity_type,
                   case_id=case_id, entity_id=entity_id,
                   actor_label=actor_label if actor_label is not None else (None if user else SYSTEM))
    db.add(e)
    return e


def list_entries(db: Session, lab_id, *, case_id=None, user_id=None, day: date | None = None,
                 limit: int = 100) -> list[dict]:
    """AuditService.list (UC13): newest first, filtered by case, user and day."""
    q = (select(AuditEntry, Case.case_number, User.display_name)
         .outerjoin(Case, AuditEntry.case_id == Case.case_id).outerjoin(User, AuditEntry.user_id == User.user_id)
         .where(AuditEntry.lab_id == lab_id))
    if case_id:
        q = q.where(AuditEntry.case_id == case_id)
    if user_id:
        q = q.where(AuditEntry.user_id == user_id)
    if day:
        start = datetime.combine(day, time.min, tzinfo=UTC)
        q = q.where(AuditEntry.at >= start, AuditEntry.at < start + timedelta(days=1))
    q = q.order_by(AuditEntry.at.desc(), AuditEntry.audit_id.desc()).limit(min(limit, 500))
    return [{"audit_id": str(a.audit_id), "at": a.at, "case_id": str(a.case_id) if a.case_id else None,
             "case_number": num, "actor": name or a.actor_label or SYSTEM,
             "user_id": str(a.user_id) if a.user_id else None, "action": a.action, "entity_type": a.entity_type}
            for a, num, name in db.execute(q)]


class AuditService:
    """AuditService «control» of the class diagram."""
    record = staticmethod(record)
    list = staticmethod(list_entries)
