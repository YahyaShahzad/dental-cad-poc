"""LabService «control» (UC16, UC19): lab registration and tenant management.

Not part of the POC: the structure follows the class diagram and the Lab state machine
(pending -> active -> suspended -> active, domain/models/tenancy.py), every operation raises NotInPocError (501)."""
from ..not_in_poc import not_in_poc


def register(db, lab_name: str, admin_name: str, email: str, password: str):
    """UC19: create a pending lab and its first Lab Admin (User status pending) and send the verification e-mail."""
    not_in_poc("Lab registration")


def activate(db, token: str):
    """UC19: confirmRegistration; Lab pending -> active, first admin pending -> active."""
    not_in_poc("Lab registration")


def suspend(db, lab_id):
    """UC16: Lab active -> suspended."""
    not_in_poc("Lab management")


def reactivate(db, lab_id):
    """UC16: Lab suspended -> active."""
    not_in_poc("Lab management")


def list_labs(db):
    """UC16: all labs for the Platform Admin."""
    not_in_poc("Lab management")


class LabService:
    register = staticmethod(register)
    activate = staticmethod(activate)
    suspend = staticmethod(suspend)
    reactivate = staticmethod(reactivate)
    list = staticmethod(list_labs)
