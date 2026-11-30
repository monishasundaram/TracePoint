"""evidence, processing jobs, metadata, chunks, chain of custody

Revision ID: 0002_evidence
Revises: 0001_initial
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = "0002_evidence"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

ENUM_DEFS = {
    "evidence_type": ("pdf", "txt", "csv", "json", "jpeg", "png"),
    "evidence_category": ("document", "image", "log", "structured_data", "other"),
    "evidence_status": ("uploaded", "queued", "processing", "processed", "failed", "unsupported"),
    "integrity_status": ("unverified", "verified", "mismatch", "missing"),
    "job_kind": ("analyze", "reprocess", "verify_hash"),
    "job_status": ("queued", "running", "succeeded", "failed", "cancelled"),
    "presence": ("present", "absent", "unsupported"),
}


def _enum(name: str) -> pg.ENUM:
    return pg.ENUM(*ENUM_DEFS[name], name=name, create_type=False)


def _uuid_pk() -> sa.Column:
    return sa.Column(
        "id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
    )


def _ts(name: str, nullable: bool = False, default_now: bool = True) -> sa.Column:
    return sa.Column(
        name, sa.TIMESTAMP(timezone=True), nullable=nullable,
        server_default=sa.text("now()") if default_now else None,
    )


def _fk(column: str, target: str, ondelete: str | None = None, nullable: bool = False) -> sa.Column:
    return sa.Column(
        column, pg.UUID(as_uuid=True), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable
    )


def upgrade() -> None:
    bind = op.get_bind()
    for name in ENUM_DEFS:
        pg.ENUM(*ENUM_DEFS[name], name=name).create(bind, checkfirst=True)

    # ---- evidence ------------------------------------------------------
    op.create_table(
        "evidence",
        _uuid_pk(),
        _fk("investigation_id", "investigations.id", "RESTRICT"),
        sa.Column("evidence_no", sa.Integer, nullable=False),
        sa.Column("original_filename", sa.Text, nullable=False),
        sa.Column("declared_mime", sa.Text, nullable=True),
        sa.Column("detected_type", _enum("evidence_type"), nullable=False),
        sa.Column("size_bytes", sa.BigInteger, nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("storage_key", sa.Text, nullable=False),
        _fk("duplicate_of_id", "evidence.id", "RESTRICT", nullable=True),
        sa.Column("description", sa.Text, nullable=False, server_default=sa.text("''")),
        sa.Column("category", _enum("evidence_category"), nullable=False, server_default=sa.text("'other'")),
        sa.Column("tags", pg.ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("status", _enum("evidence_status"), nullable=False, server_default=sa.text("'uploaded'")),
        sa.Column("integrity_status", _enum("integrity_status"), nullable=False, server_default=sa.text("'unverified'")),
        _ts("last_verified_at", nullable=True, default_now=False),
        sa.Column("processing_config", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        _fk("uploaded_by", "users.id"),
        sa.Column(
            "search_vector", pg.TSVECTOR,
            sa.Computed(
                "to_tsvector('simple', coalesce(original_filename, '') || ' ' || coalesce(description, ''))",
                persisted=True,
            ),
        ),
        _ts("created_at"),
        _ts("updated_at"),
        sa.UniqueConstraint("investigation_id", "evidence_no", name="uq_evidence_investigation_id_evidence_no"),
        sa.CheckConstraint("size_bytes > 0", name="size_positive"),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
    )
    op.create_index("ix_evidence_investigation_id_sha256", "evidence", ["investigation_id", "sha256"])
    op.create_index("ix_evidence_investigation_id_status", "evidence", ["investigation_id", "status"])
    op.create_index("ix_evidence_investigation_id_detected_type", "evidence", ["investigation_id", "detected_type"])
    op.create_index("ix_evidence_tags", "evidence", ["tags"], postgresql_using="gin")
    op.create_index("ix_evidence_search_vector", "evidence", ["search_vector"], postgresql_using="gin")

    # ---- processing jobs -----------------------------------------------
    op.create_table(
        "evidence_processing_jobs",
        _uuid_pk(),
        _fk("evidence_id", "evidence.id", "RESTRICT"),
        sa.Column("kind", _enum("job_kind"), nullable=False),
        sa.Column("status", _enum("job_status"), nullable=False, server_default=sa.text("'queued'")),
        sa.Column("processor_name", sa.Text, nullable=True),
        sa.Column("processor_version", sa.Text, nullable=True),
        sa.Column("config", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("config_hash", sa.String(64), nullable=True),
        sa.Column("input_sha256", sa.String(64), nullable=True),
        sa.Column("attempts", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("error_code", sa.Text, nullable=True),
        sa.Column("error_message", sa.Text, nullable=True),
        sa.Column("summary", pg.JSONB, nullable=True),
        _fk("requested_by", "users.id", nullable=True),
        sa.Column("locked_by", sa.Text, nullable=True),
        _ts("locked_at", nullable=True, default_now=False),
        _ts("queued_at"),
        _ts("started_at", nullable=True, default_now=False),
        _ts("finished_at", nullable=True, default_now=False),
    )
    op.create_index("ix_evidence_processing_jobs_status_queued_at", "evidence_processing_jobs", ["status", "queued_at"])
    op.create_index("ix_evidence_processing_jobs_evidence_id", "evidence_processing_jobs", ["evidence_id"])

    # ---- metadata ------------------------------------------------------
    op.create_table(
        "evidence_metadata",
        _uuid_pk(),
        _fk("evidence_id", "evidence.id", "RESTRICT"),
        _fk("job_id", "evidence_processing_jobs.id"),
        sa.Column("namespace", sa.Text, nullable=False),
        sa.Column("key", sa.Text, nullable=False),
        sa.Column("presence", _enum("presence"), nullable=False, server_default=sa.text("'present'")),
        sa.Column("value", pg.JSONB, nullable=True),
        sa.UniqueConstraint("job_id", "namespace", "key", name="uq_evidence_metadata_job_id_namespace_key"),
    )
    op.create_index(
        "ix_evidence_metadata_evidence_id_namespace_key", "evidence_metadata",
        ["evidence_id", "namespace", "key"],
    )

    # ---- extracted text chunks (retrieval units) -----------------------
    op.create_table(
        "evidence_chunks",
        _uuid_pk(),
        _fk("evidence_id", "evidence.id", "RESTRICT"),
        _fk("job_id", "evidence_processing_jobs.id"),
        sa.Column("chunk_index", sa.Integer, nullable=False),
        sa.Column("locator", pg.JSONB, nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column(
            "search_vector", pg.TSVECTOR,
            sa.Computed("to_tsvector('simple', content)", persisted=True),
        ),
        sa.UniqueConstraint("job_id", "chunk_index", name="uq_evidence_chunks_job_id_chunk_index"),
    )
    op.create_index("ix_evidence_chunks_evidence_id", "evidence_chunks", ["evidence_id"])
    op.create_index("ix_evidence_chunks_search_vector", "evidence_chunks", ["search_vector"], postgresql_using="gin")

    # ---- chain of custody (append-only, hash-chained) ------------------
    op.create_table(
        "chain_of_custody",
        _uuid_pk(),
        _fk("investigation_id", "investigations.id", "RESTRICT"),
        _fk("evidence_id", "evidence.id", "RESTRICT", nullable=True),
        sa.Column("seq", sa.BigInteger, nullable=False),
        sa.Column("action", sa.Text, nullable=False),
        _fk("actor_id", "users.id"),
        _ts("occurred_at", default_now=False),
        sa.Column("details", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("entry_hash", sa.String(64), nullable=False),
        sa.UniqueConstraint("investigation_id", "seq", name="uq_chain_of_custody_investigation_id_seq"),
        sa.CheckConstraint("seq >= 1", name="seq_positive"),
        sa.CheckConstraint(
            "prev_hash ~ '^[0-9a-f]{64}$' AND entry_hash ~ '^[0-9a-f]{64}$'", name="hash_format"
        ),
    )
    op.create_index("ix_chain_of_custody_evidence_id_seq", "chain_of_custody", ["evidence_id", "seq"])
    op.execute(
        "CREATE TRIGGER chain_of_custody_no_update_delete BEFORE UPDATE OR DELETE ON chain_of_custody "
        "FOR EACH ROW EXECUTE FUNCTION tracepoint_forbid_mutation()"
    )
    op.execute(
        "CREATE TRIGGER chain_of_custody_no_truncate BEFORE TRUNCATE ON chain_of_custody "
        "FOR EACH STATEMENT EXECUTE FUNCTION tracepoint_forbid_mutation()"
    )


def downgrade() -> None:
    bind = op.get_bind()
    op.drop_table("chain_of_custody")
    op.drop_table("evidence_chunks")
    op.drop_table("evidence_metadata")
    op.drop_table("evidence_processing_jobs")
    op.drop_table("evidence")
    for name in reversed(list(ENUM_DEFS)):
        pg.ENUM(*ENUM_DEFS[name], name=name).drop(bind, checkfirst=True)