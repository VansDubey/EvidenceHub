from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

if TYPE_CHECKING:
    from .article_topic import ArticleTopic
    from .dossier_citation import DossierCitation


class Article(Base):
    __tablename__ = "articles"
    __table_args__ = (
        UniqueConstraint("pmid", name="uq_articles_pmid"),
        CheckConstraint(
            "length(trim(pmid)) > 0",
            name="ck_articles_pmid_nonempty",
        ),
        CheckConstraint(
            "length(trim(title)) > 0",
            name="ck_articles_title_nonempty",
        ),
        CheckConstraint(
            "date_precision IN ('day', 'month', 'year', 'range', 'season', 'invalid', 'missing')",
            name="ck_articles_date_precision",
        ),
        CheckConstraint(
            "quality_status IN ('valid', 'flagged')",
            name="ck_articles_quality_status",
        ),
        Index("ix_articles_publication_date", "publication_date"),
        Index("ix_articles_publication_year", "publication_year"),
        Index("ix_articles_in_embedding_sample", "in_embedding_sample"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    pmid: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    abstract: Mapped[str | None] = mapped_column(Text, nullable=True)
    journal: Mapped[str | None] = mapped_column(Text, nullable=True)
    publication_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    publication_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    date_precision: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default="missing",
    )
    publication_types: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'[]'::jsonb"),
    )
    in_embedding_sample: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("false"),
    )
    quality_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default="valid",
    )
    doi: Mapped[str | None] = mapped_column(String(255), nullable=True)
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
    article_topics: Mapped[list[ArticleTopic]] = relationship(
        back_populates="article",
        passive_deletes="all",
    )
    dossier_citations: Mapped[list[DossierCitation]] = relationship(
        back_populates="article",
        passive_deletes="all",
    )
