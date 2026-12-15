"""Declarative base, shared column helpers and the value sets used by CHECK constraints."""
import os
import threading
import time
import uuid
from datetime import datetime

from sqlalchemy import DateTime, MetaData, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING = {"ix": "ix_%(column_0_label)s", "uq": "uq_%(table_name)s_%(column_0_name)s",
          "ck": "ck_%(table_name)s_%(constraint_name)s", "fk": "fk_%(table_name)s_%(column_0_name)s",
          "pk": "pk_%(table_name)s"}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


_last = [0, 0]  # (ms, sequence) for monotonic ids within one millisecond
_lock = threading.Lock()


def uuid7() -> uuid.UUID:
    """Time-ordered UUID (RFC 9562 v7, 12-bit sequence in rand_a). The ERD gives `job`, `scan`, `notification`
    no creation time, so ids made by the app sort by creation; raw SQL inserts fall back to gen_random_uuid()."""
    with _lock:
        ms = time.time_ns() // 1_000_000
        if ms <= _last[0]:
            ms, seq = _last[0], _last[1] + 1
            if seq > 0xFFF:
                ms, seq = ms + 1, 0
        else:
            seq = 0
        _last[0], _last[1] = ms, seq
    rand = int.from_bytes(os.urandom(8), "big") & ((1 << 62) - 1)
    return uuid.UUID(int=(ms << 80) | (0x7 << 76) | (seq << 64) | (0b10 << 62) | rand)


def uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7,
                         server_default=text("gen_random_uuid()"))


def ts_now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


def in_list(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


# Value sets (DATABASE_DESIGN.md §2 "Value sets"). The ERD lists no values; these come from the UI.
ROLES = ("lab_technician", "lab_admin", "platform_admin")
CASE_STATUS = ("queued", "processing", "ready_for_review", "dentist_approval", "exported", "failed")
RESTORATIONS = ("single_crown",)
MATERIALS = ("zirconia", "metal", "pfm")
SHADES = ("A1", "A2", "A3", "A3.5", "A4", "B1", "B2", "B3", "B4", "C1", "C2", "C3", "C4", "D2", "D3", "D4")
SCAN_FORMATS = ("stl", "ply", "obj")
JAWS = ("upper", "lower")
JOB_TYPES = ("segmentation", "tooth_extraction", "gumline", "margin", "contacts", "insertion", "undercut",
             "report", "export", "evaluation", "crown", "constraint_check", "mesh_repair", "dimensions")
JOB_STATUS = ("queued", "running", "succeeded", "failed", "cancelled")
DESIGN_STATUS = ("designed", "approved")  # Design state machine (Milestone 2, migration 0004)
ACTIVE_STATUS = ("active", "inactive")  # subscription
LAB_STATUS = ("pending", "active", "suspended")  # Lab state machine (0004)
USER_STATUS = ("invited", "pending", "active", "removed")  # User state machine (0004)
INVITATION_STATUS = ("pending", "accepted", "cancelled", "expired")  # Invitation state machine (0004)

# Job state machine of the Milestone 2 diagrams (QUEUED, PROCESSING, AWAITING_TOOTH_CONFIRMATION, DESIGNED,
# EXPORTED, FAILED). The diagram has one job per case run; the POC stores one `job` row per module with JOB_STATUS,
# so this state is derived for the whole pipeline of a case (case_service.job_state), not stored.
JOB_STATE = ("QUEUED", "PROCESSING", "AWAITING_TOOTH_CONFIRMATION", "DESIGNED", "EXPORTED", "FAILED")


class InvalidTransition(ValueError):
    """A status change that the entity's state machine does not allow."""


class StatusMachine:
    """Mixin: entities own their status rules (coding architecture diagram). TRANSITIONS maps a status to the
    statuses it may move to; `move_to` refuses anything else."""
    TRANSITIONS: dict[str, tuple[str, ...]] = {}

    def can_move_to(self, status: str) -> bool:
        return status in self.TRANSITIONS.get(self.status, ())

    def move_to(self, status: str) -> None:
        if not self.can_move_to(status):
            raise InvalidTransition(f"{type(self).__name__} cannot go from {self.status} to {status}")
        self.status = status
