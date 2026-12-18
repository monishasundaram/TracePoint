"""investigation-scoped AI conversations and validated assistant messages

Revision ID: 0006_ai_assistant
Revises: 0005_graph
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = "0006_ai_assistant"
down_revision = "0005_graph"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    pg.ENUM("user", "assistant", name="message_role").create(bind, checkfirst=True)
    op.create_table(
        "ai_conversations",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("investigation_id", pg.UUID(as_uuid=True), sa.ForeignKey("investigations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("user_id", pg.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("title", sa.Text, nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_ai_conversations_investigation_created", "ai_conversations", ["investigation_id", "created_at"])
    op.create_index("ix_ai_conversations_user_created", "ai_conversations", ["user_id", "created_at"])
    op.create_table(
        "ai_messages",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("conversation_id", pg.UUID(as_uuid=True), sa.ForeignKey("ai_conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", pg.ENUM("user", "assistant", name="message_role", create_type=False), nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("mode", sa.Text, nullable=True),
        sa.Column("structured", pg.JSONB, nullable=True),
        sa.Column("citations", pg.JSONB, nullable=True),
        sa.Column("retrieval", pg.JSONB, nullable=True),
        sa.Column("validation", pg.JSONB, nullable=True),
        sa.Column("provider", sa.Text, nullable=True),
        sa.Column("model", sa.Text, nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_ai_messages_conversation_created", "ai_messages", ["conversation_id", "created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    op.drop_table("ai_messages")
    op.drop_table("ai_conversations")
    pg.ENUM("user", "assistant", name="message_role").drop(bind, checkfirst=True)
