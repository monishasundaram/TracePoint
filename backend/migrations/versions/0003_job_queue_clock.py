"""job queue ordering: stamp jobs with the real insertion time

Revision ID: 0003_job_queue_clock
Revises: 0002_evidence
"""
from alembic import op

revision = "0003_job_queue_clock"
down_revision = "0002_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # now() is frozen at transaction start, so jobs queued in one transaction would tie.
    op.execute(
        "ALTER TABLE evidence_processing_jobs ALTER COLUMN queued_at SET DEFAULT clock_timestamp()"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE evidence_processing_jobs ALTER COLUMN queued_at SET DEFAULT now()")