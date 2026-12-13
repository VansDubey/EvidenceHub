from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

if TYPE_CHECKING:
    from .article import Article
    from .dossier import Dossier


class DossierCitation(Base):
    __tablename__ = "dossier_citations"
    __table_args__ = (
        CheckConstraint(
            "evidence_type IN ('supporting', 'contradicting')",
            name="ck_dossier_citations_evidence_type",
        ),
        UniqueConstraint(
            "dossier_id",
            "article_id",
            "evidence_type",
            name="uq_dossier_citations_dossier_article_type",
        ),
        Index("ix_dossier_citations_article_id", "article_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dossier_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("dossiers.id", ondelete="CASCADE"),
        nullable=False,
    )
    article_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("articles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    evidence_type: Mapped[str] = mapped_column(String(20), nullable=False)
    evidence_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    dossier: Mapped[Dossier] = relationship(back_populates="citations")
    article: Mapped[Article] = relationship(back_populates="dossier_citations")
