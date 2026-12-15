"""MeteringService: one usage_record per case, written on the first successful export (DATABASE_DESIGN §5)."""
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..domain.models import UsageRecord
from ..gateways.billing import current_plan


def record_once(db: Session, lab_id, case_id) -> bool:
    if db.scalar(select(UsageRecord).where(UsageRecord.case_id == case_id)):
        return False
    db.add(UsageRecord(lab_id=lab_id, case_id=case_id))
    return True


def usage(db: Session, lab_id) -> dict:
    start = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    used = db.scalar(select(func.count()).select_from(UsageRecord)
                     .where(UsageRecord.lab_id == lab_id, UsageRecord.recorded_at >= start)) or 0
    plan = current_plan(db, lab_id)
    allowance = plan.monthly_limit if plan else 0
    return {"used": used, "allowance": allowance, "plan": plan.name if plan else None, "mode": "test",
            "period_start": start.date().isoformat(),
            "ratio": round(used / allowance, 3) if allowance else None,
            "warning": bool(allowance) and used / allowance >= 0.8}


class MeteringService:
    """MeteringService «control» of the class diagram."""
    record_usage = staticmethod(record_once)
    summary = staticmethod(usage)
