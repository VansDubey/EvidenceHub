from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class TopicYearTrend(Base):
    __tablename__ = "topic_year_trends"
    __table_args__ = (
        UniqueConstraint(
            "topic_slug",
            "publication_year",
            name="uq_topic_year_trends_topic_year",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            "length(trim(run_id)) > 0",
            name="ck_topic_year_trends_run_id_nonempty",
        ),
        CheckConstraint(
            "length(trim(topic_slug)) > 0",
            name="ck_topic_year_trends_topic_slug_nonempty",
        ),
        CheckConstraint("article_count >= 0", name="ck_topic_year_trends_article_count_nonneg"),
        CheckConstraint(
            "abstract_present_count >= 0",
            name="ck_topic_year_trends_abstract_present_nonneg",
        ),
        CheckConstraint(
            "sampled_article_count >= 0",
            name="ck_topic_year_trends_sampled_nonneg",
        ),
        Index("ix_topic_year_trends_topic_year", "topic_slug", "publication_year"),
        Index("ix_topic_year_trends_run_id", "run_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    topic_slug: Mapped[str] = mapped_column(String(100), nullable=False)
    publication_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    article_count: Mapped[int] = mapped_column(BigInteger, nullable=False)
    abstract_present_count: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sampled_article_count: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class MeshTermFrequency(Base):
    __tablename__ = "mesh_term_frequency"
    __table_args__ = (
        UniqueConstraint(
            "topic_slug",
            "descriptor_name",
            name="uq_mesh_term_frequency_topic_descriptor",
        ),
        CheckConstraint(
            "length(trim(run_id)) > 0",
            name="ck_mesh_term_frequency_run_id_nonempty",
        ),
        CheckConstraint(
            "length(trim(topic_slug)) > 0",
            name="ck_mesh_term_frequency_topic_slug_nonempty",
        ),
        CheckConstraint(
            "length(trim(descriptor_name)) > 0",
            name="ck_mesh_term_frequency_descriptor_nonempty",
        ),
        CheckConstraint(
            "article_count >= 0",
            name="ck_mesh_term_frequency_article_count_nonneg",
        ),
        Index("ix_mesh_term_frequency_topic_count", "topic_slug", "article_count"),
        Index("ix_mesh_term_frequency_run_id", "run_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    topic_slug: Mapped[str] = mapped_column(String(100), nullable=False)
    descriptor_name: Mapped[str] = mapped_column(Text, nullable=False)
    article_count: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class DataQualityResult(Base):
    __tablename__ = "data_quality_results"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "rule_name",
            name="uq_data_quality_results_run_rule",
        ),
        CheckConstraint(
            "length(trim(run_id)) > 0",
            name="ck_data_quality_results_run_id_nonempty",
        ),
        CheckConstraint(
            "length(trim(rule_name)) > 0",
            name="ck_data_quality_results_rule_name_nonempty",
        ),
        CheckConstraint("passed_count >= 0", name="ck_data_quality_results_passed_nonneg"),
        CheckConstraint("failed_count >= 0", name="ck_data_quality_results_failed_nonneg"),
        CheckConstraint(
            "total_count >= 0 AND passed_count + failed_count = total_count",
            name="ck_data_quality_results_total_reconciles",
        ),
        CheckConstraint(
            "pass_rate >= 0 AND pass_rate <= 100",
            name="ck_data_quality_results_pass_rate_range",
        ),
        CheckConstraint(
            "status IN ('passed', 'warning', 'failed')",
            name="ck_data_quality_results_status",
        ),
        Index("ix_data_quality_results_run_id", "run_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_name: Mapped[str] = mapped_column(String(100), nullable=False)
    passed_count: Mapped[int] = mapped_column(BigInteger, nullable=False)
    failed_count: Mapped[int] = mapped_column(BigInteger, nullable=False)
    total_count: Mapped[int] = mapped_column(BigInteger, nullable=False)
    pass_rate: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
