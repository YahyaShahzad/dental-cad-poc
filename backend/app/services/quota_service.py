"""QuotaService (stub): always allows in the POC (API_SPECIFICATION §2, §9)."""


def check(db, lab_id) -> bool:
    return True


class QuotaService:
    """QuotaService «control» of the class diagram (stub: always allows)."""
    check = staticmethod(check)
