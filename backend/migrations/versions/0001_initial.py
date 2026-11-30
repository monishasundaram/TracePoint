"""initial: identity, investigations, notes, audit chain

Revision ID: 0001_initial
Revises:
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

STATUS_VALUES = ("open", "active", "on_hold", "closed", "archived")
ROLE_VALUES = ("lead", "member")

status_enum = pg.ENUM(*STATUS_VALUES, name="investigation_status", create_type=False)
member_role_enum = pg.ENUM(*ROLE_VALUES, name="member_role", create_type=False)


def _uuid_pk() -> sa.Column:
    return sa.Column(
        "id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
    )


def _ts(name: str, nullable: bool = False, default_now: bool = True) -> sa.Column:
    return sa.Column(
        name,
        sa.TIMESTAMP(timezone=True),
        nullable=nullable,
        server_default=sa.text("now()") if default_now else None,
    )


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")
    status_enum.create(bind, checkfirst=True)
    member_role_enum.create(bind, checkfirst=True)

    # ---- roles / users -------------------------------------------------
    op.create_table(
        "roles",
        sa.Column("id", sa.SmallInteger, primary_key=True, autoincrement=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.UniqueConstraint("name"),
    )
    op.execute("INSERT INTO roles (name) VALUES ('administrator'), ('investigator')")

    op.create_table(
        "users",
        _uuid_pk(),
        sa.Column("email", pg.CITEXT, nullable=False),
        sa.Column("display_name", sa.Text, nullable=False),
        sa.Column("password_hash", sa.Text, nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("failed_login_count", sa.Integer, nullable=False, server_default=sa.text("0")),
        _ts("locked_until", nullable=True, default_now=False),
        _ts("last_login_at", nullable=True, default_now=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.UniqueConstraint("email"),
        sa.CheckConstraint("failed_login_count >= 0", name="failed_login_count_non_negative"),
    )

    op.create_table(
        "user_roles",
        sa.Column("user_id", pg.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("role_id", sa.SmallInteger, sa.ForeignKey("roles.id"), primary_key=True),
    )

    op.create_table(
        "refresh_tokens",
        _uuid_pk(),
        sa.Column("user_id", pg.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("family_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        _ts("expires_at", default_now=False),
        _ts("revoked_at", nullable=True, default_now=False),
        _ts("created_at"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"])
    op.create_index("ix_refresh_tokens_family_id", "refresh_tokens", ["family_id"])

    # ---- investigations ------------------------------------------------
    op.execute("CREATE SEQUENCE investigation_case_seq START 1")
    op.create_table(
        "investigations",
        _uuid_pk(),
        sa.Column(
            "case_number", sa.Text, nullable=False,
            server_default=sa.text(
                "'INV-' || to_char(now(), 'YYYY') || '-' || "
                "lpad(nextval('investigation_case_seq')::text, 4, '0')"
            ),
        ),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=sa.text("''")),
        sa.Column("status", status_enum, nullable=False, server_default=sa.text("'open'")),
        sa.Column("tags", pg.ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("is_synthetic", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("created_by", pg.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        _ts("archived_at", nullable=True, default_now=False),
        _ts("deleted_at", nullable=True, default_now=False),
        sa.Column(
            "search_vector", pg.TSVECTOR,
            sa.Computed(
                "to_tsvector('simple', coalesce(title, '') || ' ' || coalesce(description, ''))",
                persisted=True,
            ),
        ),
        _ts("created_at"),
        _ts("updated_at"),
        sa.UniqueConstraint("case_number"),
        sa.CheckConstraint("char_length(title) BETWEEN 3 AND 200", name="title_length"),
    )
    op.create_index(
        "ix_investigations_status_active", "investigations", ["status"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("ix_investigations_tags", "investigations", ["tags"], postgresql_using="gin")
    op.create_index(
        "ix_investigations_search_vector", "investigations", ["search_vector"], postgresql_using="gin"
    )

    op.create_table(
        "investigation_members",
        sa.Column("investigation_id", pg.UUID(as_uuid=True), sa.ForeignKey("investigations.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("user_id", pg.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("member_role", member_role_enum, nullable=False, server_default=sa.text("'member'")),
        sa.Column("added_by", pg.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        _ts("added_at"),
    )
    op.create_index("ix_investigation_members_user_id", "investigation_members", ["user_id"])

    op.create_table(
        "investigation_notes",
        _uuid_pk(),
        sa.Column("investigation_id", pg.UUID(as_uuid=True), sa.ForeignKey("investigations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("author_id", pg.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("pinned", sa.Boolean, nullable=False, server_default=sa.text("false")),
        _ts("created_at"),
        _ts("updated_at"),
    )
    op.create_index(
        "ix_investigation_notes_investigation_id_created_at",
        "investigation_notes", ["investigation_id", "created_at"],
    )

    # ---- audit log (append-only, hash-chained) -------------------------
    op.create_table(
        "audit_logs",
        _uuid_pk(),
        sa.Column("scope", sa.Text, nullable=False),
        sa.Column("seq", sa.BigInteger, nullable=False),
        sa.Column("actor_id", pg.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("action", sa.Text, nullable=False),
        sa.Column("target_type", sa.Text, nullable=True),
        sa.Column("target_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("ip", sa.Text, nullable=True),
        sa.Column("user_agent", sa.Text, nullable=True),
        sa.Column("details", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        _ts("occurred_at", default_now=False),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("entry_hash", sa.String(64), nullable=False),
        sa.UniqueConstraint("scope", "seq", name="uq_audit_logs_scope_seq"),
        sa.CheckConstraint("seq >= 1", name="seq_positive"),
        sa.CheckConstraint(
            "prev_hash ~ '^[0-9a-f]{64}$' AND entry_hash ~ '^[0-9a-f]{64}$'", name="hash_format"
        ),
    )
    op.create_index("ix_audit_logs_actor_id_occurred_at", "audit_logs", ["actor_id", "occurred_at"])

    op.execute(
        """
        CREATE FUNCTION tracepoint_forbid_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION USING
                MESSAGE = 'append-only table: ' || TG_TABLE_NAME,
                ERRCODE = 'integrity_constraint_violation';
        END;
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER audit_logs_no_update_delete BEFORE UPDATE OR DELETE ON audit_logs "
        "FOR EACH ROW EXECUTE FUNCTION tracepoint_forbid_mutation()"
    )
    op.execute(
        "CREATE TRIGGER audit_logs_no_truncate BEFORE TRUNCATE ON audit_logs "
        "FOR EACH STATEMENT EXECUTE FUNCTION tracepoint_forbid_mutation()"
    )


def downgrade() -> None:
    bind = op.get_bind()
    op.drop_table("audit_logs")  # drops its triggers with it
    op.execute("DROP FUNCTION IF EXISTS tracepoint_forbid_mutation()")
    op.drop_table("investigation_notes")
    op.drop_table("investigation_members")
    op.drop_table("investigations")
    op.execute("DROP SEQUENCE IF EXISTS investigation_case_seq")
    op.drop_table("refresh_tokens")
    op.drop_table("user_roles")
    op.drop_table("users")
    op.drop_table("roles")
    member_role_enum.drop(bind, checkfirst=True)
    status_enum.drop(bind, checkfirst=True)