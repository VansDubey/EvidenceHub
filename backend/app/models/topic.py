from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, CheckConstraint, DateTime, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

if TYPE_CHECKING:
    from .article_topic import ArticleTopic
    from .dossier import Dossier


class Topic(Base):
    __tablename__ = "topics"
    __table_args__ = (
        UniqueConstraint("gene_name", "disease_name", name="uq_topics_gene_disease"),
        CheckConstraint(
            "length(trim(gene_name)) > 0",
            name="ck_topics_gene_name_nonempty",
        ),
        CheckConstraint(
            "length(trim(disease_name)) > 0",
            name="ck_topics_disease_name_nonempty",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    gene_name: Mapped[str] = mapped_column(String(100), nullable=False)
    disease_name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    article_topics: Mapped[list[ArticleTopic]] = relationship(
        back_populates="topic",
        passive_deletes="all",
    )
    dossiers: Mapped[list[Dossier]] = relationship(
        back_populates="topic",
        passive_deletes="all",
    )
