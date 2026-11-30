from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    TIMESTAMP, Boolean, CheckConstraint, Computed, ForeignKey, Index, Text, text,
)
from sqlalchemy.dialects.postgresql import ARRAY, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, pg_enum, uuid_pk
from app.models.user import User


class InvestigationStatus(str, enum.Enum):
    open = "open"
    active = "active"
    on_hold = "on_hold"
    closed = "closed"
    archived = "archived"


class MemberRole(str, enum.Enum):
    lead = "lead"
    member = "member"


CASE_NUMBER_DEFAULT = (
    "'INV-' || to_char(now(), 'YYYY') || '-' || "
    "lpad(nextval('investigation_case_seq')::text, 4, '0')"
)
SEARCH_VECTOR_EXPR = (
    "to_tsvector('simple', coalesce(title, '') || ' ' || coalesce(description, ''))"
)


class Investigation(Base, TimestampMixin):
    __tablename__ = "investigations"
    __table_args__ = (
        CheckConstraint("char_length(title) BETWEEN 3 AND 200", name="title_length"),
        Index("ix_investigations_status_active", "status", postgresql_where=text("deleted_at IS NULL")),
        Index("ix_investigations_tags", "tags", postgresql_using="gin"),
        Index("ix_investigations_search_vector", "search_vector", postgresql_using="gin"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    case_number: Mapped[str] = mapped_column(
        Text, unique=True, nullable=False, server_default=text(CASE_NUMBER_DEFAULT)
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    status: Mapped[InvestigationStatus] = mapped_column(
        pg_enum(InvestigationStatus, "investigation_status"),
        nullable=False,
        server_default=text("'open'"),
    )
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default=text("'{}'"))
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    archived_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    search_vector = mapped_column(TSVECTOR, Computed(SEARCH_VECTOR_EXPR, persisted=True))

    members: Mapped[list["InvestigationMember"]] = relationship(
        back_populates="investigation", lazy="selectin"
    )


class InvestigationMember(Base):
    __tablename__ = "investigation_members"
    __table_args__ = (Index("ix_investigation_members_user_id", "user_id"),)

    investigation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("investigations.id", ondelete="RESTRICT"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True
    )
    member_role: Mapped[MemberRole] = mapped_column(
        pg_enum(MemberRole, "member_role"), nullable=False, server_default=text("'member'")
    )
    added_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    added_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=text("now()"), nullable=False
    )

    investigation: Mapped[Investigation] = relationship(back_populates="members")
    user: Mapped[User] = relationship(lazy="joined", foreign_keys=[user_id])


class InvestigationNote(Base, TimestampMixin):
    __tablename__ = "investigation_notes"
    __table_args__ = (
        Index("ix_investigation_notes_investigation_id_created_at", "investigation_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("investigations.id", ondelete="RESTRICT"), nullable=False
    )
    author_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))