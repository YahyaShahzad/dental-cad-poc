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
DESIGN_STATUS = ("draft", "ready_for_review", "approved", "exported")
ACTIVE_STATUS = ("active", "inactive")
