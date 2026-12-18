"""graph entities and evidence relationships

Revision ID: 0005_graph
Revises: 0004_events
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = "0005_graph"
down_revision = "0004_events"
branch_labels = None
depends_on = None

ENUM_DEFS = {
    "entity_type": ("person", "device", "application", "ip_address", "account", "other"),
    "node_type": ("evidence", "event", "entity"),
    "relation_type": (
        "derived_from", "associated_with", "created_by", "referenced_by", "occurred_before",
        "shares_metadata_with", "connected_through_event", "duplicate_of", "mentions",
    ),
    "relation_basis": ("verified", "inferred", "manual"),
    "relation_status": ("proposed", "accepted", "rejected"),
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
    for name, values in ENUM_DEFS.items():
        pg.ENUM(*values, name=name).create(bind, checkfirst=True)

    op.create_table(
        "entities",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("investigation_id", pg.UUID(as_uuid=True), sa.ForeignKey("investigations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("entity_type", _enum("entity_type"), nullable=False),
        sa.Column("label", sa.Text, nullable=False),
        sa.Column("normalized_value", sa.String(200), nullable=False),
        sa.Column("attributes", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("origin", pg.ENUM(name="event_origin", create_type=False), nullable=False),
        sa.Column("source_evidence_id", pg.UUID(as_uuid=True), sa.ForeignKey("evidence.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("is_fictional", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("created_by", pg.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.UniqueConstraint("investigation_id", "entity_type", "normalized_value", name="uq_entities_investigation_type_value"),
        sa.CheckConstraint("length(trim(label)) BETWEEN 1 AND 200", name="entity_label_length"),
        sa.CheckConstraint("length(normalized_value) BETWEEN 1 AND 200", name="entity_normalized_length"),
        sa.CheckConstraint("origin <> 'manual' OR created_by IS NOT NULL", name="entity_manual_has_author"),
        sa.CheckConstraint("origin <> 'extracted' OR source_evidence_id IS NOT NULL", name="entity_extracted_has_source"),
    )
    op.create_index("ix_entities_investigation_id_entity_type", "entities", ["investigation_id", "entity_type"])

    op.create_table(
        "evidence_relationships",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("investigation_id", pg.UUID(as_uuid=True), sa.ForeignKey("investigations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("src_type", _enum("node_type"), nullable=False),
        sa.Column("src_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("dst_type", _enum("node_type"), nullable=False),
        sa.Column("dst_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("relation_type", _enum("relation_type"), nullable=False),
        sa.Column("basis", _enum("relation_basis"), nullable=False),
        sa.Column("status", _enum("relation_status"), nullable=False, server_default=sa.text("'accepted'")),
        sa.Column("rule_id", sa.String(100), nullable=True),
        sa.Column("rationale", sa.Text, nullable=False),
        sa.Column("confidence", sa.Numeric(3, 2), nullable=True),
        sa.Column("supporting", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_by", pg.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reviewed_by", pg.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        _ts("reviewed_at", nullable=True, default_now=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.CheckConstraint("src_id <> dst_id OR src_type <> dst_type", name="relationship_not_self_referential"),
        sa.CheckConstraint("basis <> 'inferred' OR (rule_id IS NOT NULL AND confidence IS NOT NULL)", name="relationship_inferred_has_rule_and_confidence"),
        sa.CheckConstraint("basis <> 'manual' OR created_by IS NOT NULL", name="relationship_manual_has_author"),
        sa.CheckConstraint("confidence IS NULL OR (confidence >= 0 AND confidence <= 1)", name="relationship_confidence_range"),
        sa.UniqueConstraint(
            "investigation_id", "src_type", "src_id", "dst_type", "dst_id", "relation_type", "basis",
            name="uq_relationship_investigation_endpoints_type_basis",
        ),
    )
    op.create_index("ix_relationship_investigation_src", "evidence_relationships", ["investigation_id", "src_type", "src_id"])
    op.create_index("ix_relationship_investigation_dst", "evidence_relationships", ["investigation_id", "dst_type", "dst_id"])


def downgrade() -> None:
    bind = op.get_bind()
    op.drop_table("evidence_relationships")
    op.drop_table("entities")
    for name in reversed(list(ENUM_DEFS)):
        pg.ENUM(*ENUM_DEFS[name], name=name).drop(bind, checkfirst=True)
