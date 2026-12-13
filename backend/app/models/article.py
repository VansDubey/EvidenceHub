from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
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
        Index("ix_articles_publication_date", "publication_date"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    pmid: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    abstract: Mapped[str | None] = mapped_column(Text, nullable=True)
    journal: Mapped[str | None] = mapped_column(Text, nullable=True)
    publication_date: Mapped[date | None] = mapped_column(Date, nullable=True)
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
