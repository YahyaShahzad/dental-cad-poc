"""Allow anatomical dimensions in the existing job table."""
import sqlalchemy as sa
from alembic import op

revision = "0003_dimensions_job"
down_revision = "0002_poc_additions"
branch_labels = None
depends_on = None

PREVIOUS = ("segmentation", "tooth_extraction", "gumline", "margin", "contacts", "insertion", "undercut",
            "report", "export", "evaluation", "crown", "constraint_check", "mesh_repair")


def upgrade() -> None:
    op.execute("ALTER TABLE job DROP CONSTRAINT IF EXISTS ck_job_ck_job_type, DROP CONSTRAINT IF EXISTS ck_job_type")
    op.create_check_constraint(op.f("ck_job_type"), "job", sa.column("type").in_((*PREVIOUS, "dimensions")))


def downgrade() -> None:
    op.drop_constraint(op.f("ck_job_type"), "job", type_="check")
    # Preserve historical dimensions rows during rollback.
    op.create_check_constraint(op.f("ck_job_ck_job_type"), "job", sa.column("type").in_(PREVIOUS),
                               postgresql_not_valid=True)
