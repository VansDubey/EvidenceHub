from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class ArticleChunk(Base):
    __tablename__ = "article_chunks"
    __table_args__ = (
        UniqueConstraint("pmid", "chunk_index", name="uq_article_chunks_pmid_index"),
        CheckConstraint("length(trim(pmid)) > 0", name="ck_article_chunks_pmid_nonempty"),
        CheckConstraint("chunk_index >= 0", name="ck_article_chunks_index_nonneg"),
        CheckConstraint(
            "length(trim(chunk_text)) > 0",
            name="ck_article_chunks_text_nonempty",
        ),
        Index("ix_article_chunks_pmid", "pmid"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    pmid: Mapped[str] = mapped_column(
        String(20),
        ForeignKey("articles.pmid", ondelete="CASCADE"),
        nullable=False,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_text: Mapped[str] = mapped_column(Text, nullable=False)
    # Stored as vector(384) when pgvector is installed (e.g. Docker pgvector/pgvector:pg16),
    # or DOUBLE PRECISION[] fallback on native Windows PostgreSQL 18.7 without pgvector.
    embedding: Mapped[list[float] | None] = mapped_column(ARRAY(Double), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )
    topic_slugs: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'[]'::jsonb"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
