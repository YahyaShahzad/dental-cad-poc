"""dental_case, scan, job, tooth_region, design, export_file.

Composition in the class diagram (Case owns Scan/Job/Design, Job owns ToothRegion, Design owns ExportFile)
maps to cascade="all, delete-orphan".
"""
import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import (StatusMachine, CASE_STATUS, DESIGN_STATUS, JAWS, JOB_STATUS, JOB_TYPES, MATERIALS, RESTORATIONS,
                   SCAN_FORMATS, SHADES, Base, in_list, ts_now, uuid_pk)

_owned = dict(cascade="all, delete-orphan", passive_deletes=False)


class Case(Base):
    __tablename__ = "dental_case"
    __table_args__ = (
        CheckConstraint(in_list("status", CASE_STATUS), name="status"),
        CheckConstraint(in_list("restoration", RESTORATIONS), name="restoration"),
        CheckConstraint(in_list("material", MATERIALS), name="material"),
        CheckConstraint(in_list("shade", SHADES), name="shade"),
        CheckConstraint("target_fdi IS NULL OR (target_fdi BETWEEN 11 AND 48)", name="target_fdi"),
        UniqueConstraint("lab_id", "case_number", name="uq_dental_case_lab_number"),  # A3
    )
    case_id: Mapped[uuid.UUID] = uuid_pk()
    lab_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lab.lab_id"), nullable=False, index=True)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.user_id"), nullable=False, index=True)
    target_fdi: Mapped[int | None] = mapped_column(Integer)
    restoration: Mapped[str] = mapped_column(Text, nullable=False, default="single_crown")
    material: Mapped[str] = mapped_column(Text, nullable=False)
    shade: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="queued")
    created_at: Mapped[datetime] = ts_now()
    case_number: Mapped[int] = mapped_column(Integer, nullable=False)  # A3

    creator = relationship("User")
    scans = relationship("Scan", back_populates="case", order_by="Scan.jaw", **_owned)
    jobs = relationship("Job", back_populates="case", **_owned)
    designs = relationship("Design", back_populates="case", order_by="Design.version", **_owned)


Index("ix_dental_case_lab_created", Case.lab_id, Case.created_at.desc())


class Scan(Base):
    __tablename__ = "scan"
    __table_args__ = (CheckConstraint(in_list("format", SCAN_FORMATS), name="format"),
                      CheckConstraint(in_list("jaw", JAWS), name="jaw"))
    scan_id: Mapped[uuid.UUID] = uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dental_case.case_id", ondelete="CASCADE"),
                                               nullable=False, index=True)
    file_key: Mapped[str] = mapped_column(Text, nullable=False)
    format: Mapped[str] = mapped_column(Text, nullable=False)
    jaw: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    original_name: Mapped[str | None] = mapped_column(Text)  # A4

    case = relationship("Case", back_populates="scans")


class Job(Base):
    __tablename__ = "job"
    __table_args__ = (CheckConstraint(in_list("type", JOB_TYPES), name="type"),
                      CheckConstraint(in_list("status", JOB_STATUS), name="status"))
    job_id: Mapped[uuid.UUID] = uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dental_case.case_id", ondelete="CASCADE"),
                                               nullable=False, index=True)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="queued")
    model_version: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)

    case = relationship("Case", back_populates="jobs")
    regions = relationship("ToothRegion", back_populates="job", order_by="ToothRegion.fdi", **_owned)


Index("ix_job_case_type_started", Job.case_id, Job.type, Job.started_at.desc())


class ToothRegion(Base):
    __tablename__ = "tooth_region"
    __table_args__ = (CheckConstraint("fdi BETWEEN 11 AND 48", name="fdi"),)
    region_id: Mapped[uuid.UUID] = uuid_pk()
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("job.job_id", ondelete="CASCADE"), nullable=False,
                                              index=True)
    fdi: Mapped[int] = mapped_column(Integer, nullable=False)
    face_count: Mapped[int] = mapped_column(Integer, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)

    job = relationship("Job", back_populates="regions")


class Design(StatusMachine, Base):
    __tablename__ = "design"
    __table_args__ = (CheckConstraint(in_list("status", DESIGN_STATUS), name="status"),
                      UniqueConstraint("case_id", "version", name="uq_design_case_version"))
    design_id: Mapped[uuid.UUID] = uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dental_case.case_id", ondelete="CASCADE"),
                                               nullable=False, index=True)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("design.design_id"), index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    mesh_key: Mapped[str | None] = mapped_column(Text)
    margin_key: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="designed")
    # Design state machine: a margin edit makes a new version (DESIGNED); approval is the dentist link (non-POC).
    TRANSITIONS = {"designed": ("approved",), "approved": ()}
    created_at: Mapped[datetime] = ts_now()

    case = relationship("Case", back_populates="designs")
    parent = relationship("Design", remote_side="Design.design_id")
    exports = relationship("ExportFile", back_populates="design", **_owned)


class ExportFile(Base):
    __tablename__ = "export_file"
    export_id: Mapped[uuid.UUID] = uuid_pk()
    design_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("design.design_id", ondelete="CASCADE"),
                                                 nullable=False, index=True)
    stl_key: Mapped[str | None] = mapped_column(Text)
    metadata_key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = ts_now()

    design = relationship("Design", back_populates="exports")
