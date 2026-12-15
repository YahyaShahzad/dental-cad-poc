"""Entity layer (ARCH.png): SQLAlchemy models for the 16 tables of the Milestone 2 ER diagram
(15 from ALL_erd.png + `invitation`, migration 0004).

Table and column names follow the ERD exactly (migration 0001). Columns added by migration 0002
(approved additions A1-A4, DATABASE_DESIGN.md §4) are marked `# A1` ... `# A4`; migration 0004 (Milestone 2
diagram alignment) adds A5 (app_user.identity_id, status) and A6 (invitation).
Python class names follow the class diagram (e.g. `Case` maps to `dental_case`).
"""
from .base import Base, InvalidTransition, StatusMachine
from .tenancy import Lab, Plan, Subscription, UsageRecord
from .users import AuditEntry, Invitation, Notification, User
from .cases import Case, Design, ExportFile, Job, Scan, ToothRegion
from .platform import MaterialRule, ToothTemplate

__all__ = ["Base", "InvalidTransition", "StatusMachine", "Lab", "Plan", "Subscription", "UsageRecord", "User", "Invitation", "AuditEntry", "Notification",
           "Case", "Scan", "Job", "ToothRegion", "Design", "ExportFile", "ToothTemplate", "MaterialRule"]
