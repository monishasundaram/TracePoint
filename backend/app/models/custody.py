from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    TIMESTAMP, BigInteger, CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, uuid_pk


class ChainOfCustody(Base):
    """Append-only, hash-chained per investigation. UPDATE/DELETE/TRUNCATE are blocked by
    database triggers (migration 0002). See ARCHITECTURE.md section 7 for the limitations."""

    __tablename__ = "chain_of_custody"
    __table_args__ = (
        UniqueConstraint("investigation_id", "seq", name="uq_chain_of_custody_investigation_id_seq"),
        CheckConstraint("seq >= 1", name="seq_positive"),
        CheckConstraint(
            "prev_hash ~ '^[0-9a-f]{64}$' AND entry_hash ~ '^[0-9a-f]{64}$'", name="hash_format"
        ),
        Index("ix_chain_of_custody_evidence_id_seq", "evidence_id", "seq"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("investigations.id", ondelete="RESTRICT"), nullable=False
    )
    evidence_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence.id", ondelete="RESTRICT")
    )
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    actor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    occurred_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    entry_hash: Mapped[str] = mapped_column(String(64), nullable=False)