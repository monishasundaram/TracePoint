"""timeline: events, event annotations, extraction job kind

Revision ID: 0004_events
Revises: 0003_job_queue_clock
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = "0004_events"
down_revision = "0003_job_queue_clock"
branch_labels = None
depends_on = None

ENUM_DEFS = {
    "event_origin": ("extracted", "manual", "inferred"),
    "timestamp_status": ("parsed", "missing", "ambiguous", "invalid"),
    "tz_basis": ("explicit_offset", "configured", "assumed_utc", "none"),
}


def _enum(name: str) -> pg.ENUM:
    return pg.ENUM(*ENUM_DEFS[name], name=name, create_type=False)


def _ts(name: str, nullable: bool = False, default_now: bool = True) -> sa.Column:
    return sa.Column(
        name, sa.TIMESTAMP(timezone=True), nullable=nullable,
        server_default=sa.text("now()") if default_now else None,
    )


def upgrade() -> None:
    bind = op.get_bind()

    # Extraction runs are recorded as jobs of their own kind so they never mix with analysis
    # jobs. (PostgreSQL 12+ allows this inside a transaction; the value is not used here.)
    op.execute("ALTER TYPE job_kind ADD VALUE IF NOT EXISTS 'extract_events'")

    for name, values in ENUM_DEFS.items():
        pg.ENUM(*values, name=name).create(bind, checkfirst=True)

    op.create_table(
        "events",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("investigation_id", pg.UUID(as_uuid=True), sa.ForeignKey("investigations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("event_no", sa.Integer, nullable=False),
        sa.Column("origin", _enum("event_origin"), nullable=False),
        _ts("occurred_at_utc", nullable=True, default_now=False),
        sa.Column("timestamp_status", _enum("timestamp_status"), nullable=False),
        sa.Column("original_timestamp_text", sa.Text, nullable=True),
        sa.Column("original_tz", sa.Text, nullable=True),
        sa.Column("tz_basis", _enum("tz_basis"), nullable=False, server_default=sa.text("'none'")),
        sa.Column("precision", sa.Text, nullable=False, server_default=sa.text("'second'")),
        sa.Column("timestamp_note", sa.Text, nullable=True),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=sa.text("''")),
        sa.Column("category", sa.Text, nullable=True),
        sa.Column("evidence_id", pg.UUID(as_uuid=True), sa.ForeignKey("evidence.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("job_id", pg.UUID(as_uuid=True), sa.ForeignKey("evidence_processing_jobs.id"), nullable=True),
        sa.Column("source_locator", pg.JSONB, nullable=True),
        sa.Column("raw_record", pg.JSONB, nullable=True),
        sa.Column("group_key", sa.Text, nullable=True),
        sa.Column("inferred_from", pg.JSONB, nullable=True),
        sa.Column("dedupe_key", sa.String(64), nullable=True),
        sa.Column("created_by", pg.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column(
            "search_vector", pg.TSVECTOR,
            sa.Computed("to_tsvector('simple', coalesce(title, '') || ' ' || coalesce(description, ''))", persisted=True),
        ),
        _ts("created_at"),
        _ts("updated_at"),
        sa.UniqueConstraint("investigation_id", "event_no", name="uq_events_investigation_id_event_no"),
        sa.CheckConstraint("event_no >= 1", name="event_no_positive"),
        sa.CheckConstraint(
            "origin <> 'extracted' OR (evidence_id IS NOT NULL AND job_id IS NOT NULL AND source_locator IS NOT NULL)",
            name="extracted_has_source",
        ),
        sa.CheckConstraint("origin <> 'manual' OR created_by IS NOT NULL", name="manual_has_author"),
        sa.CheckConstraint("origin <> 'inferred' OR inferred_from IS NOT NULL", name="inferred_has_basis"),
        sa.CheckConstraint("(timestamp_status = 'parsed') = (occurred_at_utc IS NOT NULL)", name="status_matches_time"),
    )
    op.create_index("ix_events_investigation_id_occurred_at_utc", "events", ["investigation_id", "occurred_at_utc"])
    op.create_index("ix_events_investigation_id_evidence_id", "events", ["investigation_id", "evidence_id"])
    op.create_index("ix_events_investigation_id_group_key", "events", ["investigation_id", "group_key"])
    op.create_index("ix_events_search_vector", "events", ["search_vector"], postgresql_using="gin")
    op.create_index(
        "uq_events_investigation_id_dedupe_key", "events", ["investigation_id", "dedupe_key"],
        unique=True, postgresql_where=sa.text("origin = 'extracted'"),
    )

    op.create_table(
        "event_annotations",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("event_id", pg.UUID(as_uuid=True), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False),
        sa.Column("author_id", pg.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        _ts("created_at"),
    )
    op.create_index("ix_event_annotations_event_id_created_at", "event_annotations", ["event_id", "created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    op.drop_table("event_annotations")
    op.drop_table("events")
    for name, values in reversed(list(ENUM_DEFS.items())):
        pg.ENUM(*values, name=name).drop(bind, checkfirst=True)
    # The 'extract_events' value of job_kind cannot be removed from a PostgreSQL enum; it is harmless.
