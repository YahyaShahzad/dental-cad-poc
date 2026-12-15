"""Milestone 2 diagram alignment (approved 2026-12-15, DATABASE_DESIGN.md §4, DIAGRAM_CODE_MAPPING.md).

A5 app_user.identity_id, app_user.status (invited/pending/active/removed), backfilled from `active`
A6 invitation table (16th table of the Milestone 2 ER diagram)
A7 lab.status values pending/active/suspended (inactive -> suspended)
A8 design.status values designed/approved (draft, ready_for_review, exported -> designed)

Job status values are unchanged: the diagram's Job state machine is derived per case (case_service.job_state).
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0004_diagram_alignment"
down_revision = "0003_dimensions_job"
branch_labels = None
depends_on = None


def _values(values: tuple[str, ...]) -> str:
    return ", ".join(repr(v) for v in values)


def _recheck(table: str, values: tuple[str, ...]) -> None:
    # 0001 named the constraint ck_<table>_status; with the naming convention it can read ck_<table>_ck_<table>_status.
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS ck_{table}_status, "
               f"DROP CONSTRAINT IF EXISTS ck_{table}_ck_{table}_status")
    op.execute(f"ALTER TABLE {table} ADD CONSTRAINT ck_{table}_status CHECK (status IN ({_values(values)}))")


def upgrade() -> None:
    # A5
    op.add_column("app_user", sa.Column("identity_id", sa.Text, nullable=True))
    op.add_column("app_user", sa.Column("status", sa.Text, nullable=False, server_default="active"))
    op.execute("UPDATE app_user SET status = CASE WHEN active THEN 'active' ELSE 'removed' END")
    op.execute("ALTER TABLE app_user ADD CONSTRAINT ck_app_user_status "
               "CHECK (status IN ('invited', 'pending', 'active', 'removed'))")
    # A6
    op.create_table(
        "invitation",
        sa.Column("invitation_id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("lab_id", UUID(as_uuid=True), sa.ForeignKey("lab.lab_id", name="fk_invitation_lab_id"),
                  nullable=False),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("app_user.user_id", name="fk_invitation_user_id"),
                  nullable=True),
        sa.Column("invited_by", UUID(as_uuid=True),
                  sa.ForeignKey("app_user.user_id", name="fk_invitation_invited_by"), nullable=False),
        sa.Column("token_hash", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("token_hash", name="uq_invitation_token_hash"),
    )
    op.execute("ALTER TABLE invitation ADD CONSTRAINT ck_invitation_status "
               "CHECK (status IN ('pending', 'accepted', 'cancelled', 'expired'))")
    for col in ("lab_id", "user_id", "invited_by"):
        op.create_index(f"ix_invitation_{col}", "invitation", [col])
    # A7
    op.execute("ALTER TABLE lab DROP CONSTRAINT IF EXISTS ck_lab_status, DROP CONSTRAINT IF EXISTS ck_lab_ck_lab_status")
    op.execute("UPDATE lab SET status = 'suspended' WHERE status = 'inactive'")
    _recheck("lab", ("pending", "active", "suspended"))
    # A8
    op.execute("ALTER TABLE design DROP CONSTRAINT IF EXISTS ck_design_status, "
               "DROP CONSTRAINT IF EXISTS ck_design_ck_design_status")
    op.execute("UPDATE design SET status = 'designed' WHERE status <> 'approved'")
    _recheck("design", ("designed", "approved"))


def downgrade() -> None:
    op.execute("ALTER TABLE design DROP CONSTRAINT IF EXISTS ck_design_status")
    op.execute("UPDATE design SET status = 'draft' WHERE status = 'designed'")
    _recheck("design", ("draft", "ready_for_review", "approved", "exported"))
    op.execute("ALTER TABLE lab DROP CONSTRAINT IF EXISTS ck_lab_status")
    op.execute("UPDATE lab SET status = 'inactive' WHERE status <> 'active'")
    _recheck("lab", ("active", "inactive"))
    op.drop_table("invitation")
    op.execute("ALTER TABLE app_user DROP CONSTRAINT ck_app_user_status")
    op.execute("UPDATE app_user SET active = (status = 'active')")
    op.drop_column("app_user", "status")
    op.drop_column("app_user", "identity_id")
