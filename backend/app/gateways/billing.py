"""BillingGateway (ARCH.png): in-process stub, test mode. No payment provider in the POC."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.models import Plan, Subscription

MODE = "test"


def current_plan(db: Session, lab_id) -> Plan | None:
    sub = db.scalar(select(Subscription).where(Subscription.lab_id == lab_id, Subscription.status == "active"))
    return sub.plan if sub else None


def sync_subscription(*_, **__):
    from ..not_in_poc import not_in_poc
    not_in_poc("Billing")


class BillingGateway:
    """BillingGateway «boundary» of the class diagram (mode = "test")."""
    mode = MODE
    current_plan = staticmethod(current_plan)
    sync_subscription = staticmethod(sync_subscription)
