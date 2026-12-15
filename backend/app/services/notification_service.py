"""NotificationService: in-app notifications for the users of a lab."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.models import Notification, User


def notify_lab(db: Session, lab_id, text: str, roles=("lab_technician", "lab_admin")) -> int:
    users = db.scalars(select(User).where(User.lab_id == lab_id, User.active.is_(True), User.status == "active",
                                      User.role.in_(roles)))
    n = 0
    for u in users:
        db.add(Notification(user_id=u.user_id, text=text))
        n += 1
    return n


def list_for(db: Session, user: User, limit: int = 50) -> list[Notification]:
    q = (select(Notification).where(Notification.user_id == user.user_id)
         .order_by(Notification.read_at.is_not(None), Notification.notification_id.desc()).limit(limit))
    return list(db.scalars(q))


class NotificationService:
    """NotificationService «control» of the class diagram."""
    notify = staticmethod(notify_lab)
    list_for = staticmethod(list_for)
