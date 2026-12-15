"""lab, plan, subscription, usage_record."""
import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, Float, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import ACTIVE_STATUS, LAB_STATUS, Base, StatusMachine, in_list, ts_now, uuid_pk


class Plan(Base):
    __tablename__ = "plan"
    plan_id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(Text, nullable=False)
    monthly_limit: Mapped[int] = mapped_column(Integer, nullable=False)
    price_usd: Mapped[float] = mapped_column(Float, nullable=False)


class Lab(StatusMachine, Base):
    """Lab state machine: pending -> active (confirmRegistration) <-> suspended. Registration and suspension are
    not part of the POC (LabService); seeded labs are active."""
    __tablename__ = "lab"
    __table_args__ = (CheckConstraint(in_list("status", LAB_STATUS), name="status"),)
    TRANSITIONS = {"pending": ("active",), "active": ("suspended",), "suspended": ("active",)}
    lab_id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active")
    created_at: Mapped[datetime] = ts_now()

    users = relationship("User", back_populates="lab")


class Subscription(Base):
    __tablename__ = "subscription"
    __table_args__ = (CheckConstraint(in_list("status", ACTIVE_STATUS), name="status"),)
    subscription_id: Mapped[uuid.UUID] = uuid_pk()
    lab_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lab.lab_id"), nullable=False, index=True)
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plan.plan_id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active")
    renews_on: Mapped[date | None] = mapped_column(Date)

    plan = relationship("Plan")


class UsageRecord(Base):
    __tablename__ = "usage_record"
    usage_id: Mapped[uuid.UUID] = uuid_pk()
    lab_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lab.lab_id"), nullable=False, index=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dental_case.case_id"), nullable=False, index=True)
    recorded_at: Mapped[datetime] = ts_now()

