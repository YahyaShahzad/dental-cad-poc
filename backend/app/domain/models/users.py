"""app_user, audit_entry, notification."""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import INVITATION_STATUS, ROLES, USER_STATUS, Base, StatusMachine, in_list, ts_now, uuid_pk


class User(StatusMachine, Base):
    """User state machine: invited -> active (acceptInvitation) | removed (cancelInvitation);
    pending -> active (email verified); active -> removed (removeUser). `active` (ERD 0001) stays in step with
    `status` (0004): a user can sign in only when both say active."""
    __tablename__ = "app_user"
    __table_args__ = (CheckConstraint(in_list("role", ROLES), name="role"),
                      CheckConstraint(in_list("status", USER_STATUS), name="status"))
    TRANSITIONS = {"invited": ("active", "removed"), "pending": ("active",), "active": ("removed",), "removed": ()}
    user_id: Mapped[uuid.UUID] = uuid_pk()
    lab_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lab.lab_id"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    display_name: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")  # A1
    identity_id: Mapped[str | None] = mapped_column(Text)  # A5: identity provider subject (not used in the POC)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active", server_default="active")  # A5

    lab = relationship("Lab", back_populates="users")

    def check_password(self, password: str) -> bool:
        from ...services.passwords import verify_password
        return verify_password(password, self.password_hash)

    @property
    def can_sign_in(self) -> bool:
        return self.active and self.status == "active" and (self.lab is None or self.lab.status == "active")

    def remove(self) -> None:
        self.move_to("removed")
        self.active = False


class Invitation(StatusMachine, Base):
    """invitation table of the Milestone 2 ERD (migration 0004, A6). Invitations are not part of the POC: the
    table exists, InvitationService raises not_in_poc."""
    __tablename__ = "invitation"
    __table_args__ = (CheckConstraint(in_list("status", INVITATION_STATUS), name="status"),)
    TRANSITIONS = {"pending": ("pending", "accepted", "cancelled", "expired")}
    invitation_id: Mapped[uuid.UUID] = uuid_pk()
    lab_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lab.lab_id"), nullable=False, index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.user_id"), index=True)
    invited_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.user_id"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = ts_now()


class AuditEntry(Base):
    """Append-only. user_id is nullable after migration 0002 (A2) for System / dentist-link actors."""
    __tablename__ = "audit_entry"
    audit_id: Mapped[uuid.UUID] = uuid_pk()
    lab_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lab.lab_id"), nullable=False, index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.user_id"), index=True)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    at: Mapped[datetime] = ts_now()
    case_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("dental_case.case_id"), index=True)  # A2
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))  # A2
    actor_label: Mapped[str | None] = mapped_column(Text)  # A2

    user = relationship("User")


Index("ix_audit_entry_lab_at", AuditEntry.lab_id, AuditEntry.at.desc())


class Notification(Base):
    __tablename__ = "notification"
    notification_id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.user_id"), nullable=False, index=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
