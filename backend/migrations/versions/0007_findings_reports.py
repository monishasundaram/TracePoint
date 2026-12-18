"""findings, provenance links, and generated PDF report records

Revision ID: 0007_findings_reports
Revises: 0006_ai_assistant
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = "0007_findings_reports"
down_revision = "0006_ai_assistant"
branch_labels = None
depends_on = None

ENUMS = {
    "finding_status": ("draft", "under_review", "confirmed", "rejected", "superseded"),
    "confidence_level": ("undetermined", "low", "medium", "high"),
    "link_type": ("evidence", "event", "entity", "relationship"),
}


def _enum(name: str) -> pg.ENUM:
    return pg.ENUM(*ENUMS[name], name=name, create_type=False)


def upgrade() -> None:
    bind = op.get_bind()
    for name, values in ENUMS.items():
        pg.ENUM(*values, name=name).create(bind, checkfirst=True)

    op.create_table(
        "findings",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("investigation_id", pg.UUID(as_uuid=True), sa.ForeignKey("investigations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("finding_no", sa.Integer, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("category", sa.String(100), nullable=True),
        sa.Column("summary", sa.Text, nullable=False),
        sa.Column("status", _enum("finding_status"), nullable=False, server_default=sa.text("'draft'")),
        sa.Column("confidence", _enum("confidence_level"), nullable=False, server_default=sa.text("'undetermined'")),
        sa.Column("limitations", sa.Text, nullable=False, server_default=sa.text("''")),
        sa.Column("author_id", pg.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("search_vector", pg.TSVECTOR, sa.Computed(
            "to_tsvector('simple', coalesce(title, '') || ' ' || coalesce(summary, '') || ' ' || coalesce(limitations, ''))",
            persisted=True,
        )),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("investigation_id", "finding_no", name="uq_findings_investigation_finding_no"),
        sa.CheckConstraint("finding_no >= 1", name="finding_no_positive"),
        sa.CheckConstraint("char_length(trim(title)) BETWEEN 3 AND 200", name="finding_title_length"),
        sa.CheckConstraint(
            "status NOT IN ('under_review', 'confirmed') OR confidence <> 'undetermined'",
            name="finding_status_requires_confidence",
        ),
    )
    op.create_index("ix_findings_investigation_created", "findings", ["investigation_id", "created_at"])
    op.create_index("ix_findings_investigation_status", "findings", ["investigation_id", "status"])
    op.create_index("ix_findings_search_vector", "findings", ["search_vector"], postgresql_using="gin")

    op.create_table(
        "finding_links",
        sa.Column("finding_id", pg.UUID(as_uuid=True), sa.ForeignKey("findings.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("link_type", _enum("link_type"), primary_key=True, nullable=False),
        sa.Column("target_id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("observation", sa.Text, nullable=False, server_default=sa.text("''")),
    )
    op.create_index("ix_finding_links_finding_id", "finding_links", ["finding_id"])

    op.create_table(
        "reports",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("investigation_id", pg.UUID(as_uuid=True), sa.ForeignKey("investigations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("generated_by", pg.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("storage_key", sa.Text, nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger, nullable=False),
        sa.Column("parameters", pg.JSONB, nullable=False),
        sa.Column("source_snapshot", pg.JSONB, nullable=False),
        sa.Column("generated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("size_bytes > 0", name="report_size_positive"),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="report_sha256_format"),
    )
    op.create_index("ix_reports_investigation_generated", "reports", ["investigation_id", "generated_at"])


def downgrade() -> None:
    bind = op.get_bind()
    op.drop_table("reports")
    op.drop_table("finding_links")
    op.drop_table("findings")
    for name in reversed(list(ENUMS)):
        pg.ENUM(*ENUMS[name], name=name).drop(bind, checkfirst=True)
