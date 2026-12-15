"""UsageController (UC11, UC12): plan usage (real read) and plan change (not part of the POC: 501)."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...db.session import get_db
from ...domain.models import User
from ...gateways.billing import BillingGateway
from ...services import metering_service
from ..deps import lab_admin, lab_user

router = APIRouter(tags=["usage"])

PLANS = [  # sample values from the prototype (S8); no real payment
    {"name": "Starter", "monthly_limit": 50, "current": True},
    {"name": "Professional", "monthly_limit": 200, "current": False},
    {"name": "Enterprise", "monthly_limit": None, "current": False},
]


@router.get("/usage")
def get_usage(db: Session = Depends(get_db), user: User = Depends(lab_user)):
    u = metering_service.usage(db, user.lab_id)
    return u | {"plans": [p | {"current": p["name"] == u["plan"]} for p in PLANS]}


@router.post("/usage/plan")
def change_plan(_: User = Depends(lab_admin)):
    BillingGateway.sync_subscription()
