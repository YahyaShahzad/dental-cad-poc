"""Non-POC controllers not in the class diagram (API_SPECIFICATION §9): ReviewController (dentist link, prototype
S11) and case notes. Reads return seeded data; writes return 501 not_in_poc.
UsageController and PlatformController moved to usage.py and platform.py (Milestone 2 alignment)."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.session import get_db
from ...domain.models import User
from ..deps import current_user

router = APIRouter(tags=["not in POC"])
from ...not_in_poc import NOT_IN_POC, not_in_poc  # noqa: E402,F401


@router.get("/review/{token}", tags=["review"])
def review_case(token: str, db: Session = Depends(get_db)):
    """Seeded read for the S11 prototype: token 'demo' shows the demo lab's newest case. No share links in the
    POC (D2 deferred), so every other token is 404."""
    from ...domain.models import Case, Lab
    from ...scripts.seed import DEMO_LAB
    case = None
    if token == "demo":
        case = db.scalar(select(Case).join(Lab, Lab.lab_id == Case.lab_id).where(Lab.name == DEMO_LAB)
                         .order_by(Case.created_at.desc()).limit(1))
    if case is None:
        raise HTTPException(404, "This review link is not valid.")
    return {"case_id": str(case.case_id), "case_number": case.case_number, "target_fdi": case.target_fdi,
            "status": "pending", "comments": [], "note": "Dentist link is not part of the POC (sample data)."}


@router.post("/review/{token}/approve", tags=["review"])
def review_approve(token: str):
    not_in_poc()


@router.post("/review/{token}/comments", tags=["review"])
def review_comment(token: str):
    not_in_poc()


@router.post("/cases/{case_id}/notes", tags=["cases"])
def add_note(case_id: str, _: User = Depends(current_user)):
    not_in_poc()
