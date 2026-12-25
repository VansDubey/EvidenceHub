"""add gold tables, article chunks, agent runs, and article metadata columns

Revision ID: d2f8a4b1c9e0
Revises: 9cb5a211903e
Create Date: 2026-12-24 19:26:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d2f8a4b1c9e0"
down_revision: Union[str, Sequence[str], None] = "9cb5a211903e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema with conditional pgvector, chunks, agent runs, and Gold tables."""
    bind = op.get_bind()
    has_pgvector = bool(
        bind.execute(
            sa.text("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'")
        ).scalar()
    )
    if has_pgvector:
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # 1. Extend articles with Gold/search metadata columns (safe server defaults for existing rows).
    op.add_column("articles", sa.Column("publication_year", sa.Integer(), nullable=True))
    op.add_column(
        "articles",
        sa.Column(
            "date_precision",
            sa.String(length=20),
            server_default="missing",
            nullable=False,
        ),
    )
    op.add_column(
        "articles",
        sa.Column(
            "publication_types",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "articles",
        sa.Column(
            "in_embedding_sample",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column(
        "articles",
        sa.Column(
            "quality_status",
            sa.String(length=20),
            server_default="valid",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_articles_date_precision",
        "articles",
        "date_precision IN ('day', 'month', 'year', 'range', 'season', 'invalid', 'missing')",
    )
    op.create_check_constraint(
        "ck_articles_quality_status",
        "articles",
        "quality_status IN ('valid', 'flagged')",
    )
    op.create_index("ix_articles_publication_year", "articles", ["publication_year"], unique=False)
    op.create_index(
        "ix_articles_in_embedding_sample",
        "articles",
        ["in_embedding_sample"],
        unique=False,
    )

    # 2. Create article_chunks (uses vector(384) when pgvector is available,
    #    otherwise falls back to DOUBLE PRECISION[] on native Windows PG 18.7).
    op.create_table(
        "article_chunks",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("pmid", sa.String(length=20), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("chunk_text", sa.Text(), nullable=False),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "topic_slugs",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("length(trim(pmid)) > 0", name="ck_article_chunks_pmid_nonempty"),
        sa.CheckConstraint("chunk_index >= 0", name="ck_article_chunks_index_nonneg"),
        sa.CheckConstraint(
            "length(trim(chunk_text)) > 0",
            name="ck_article_chunks_text_nonempty",
        ),
        sa.ForeignKeyConstraint(["pmid"], ["articles.pmid"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("pmid", "chunk_index", name="uq_article_chunks_pmid_index"),
    )
    if has_pgvector:
        op.execute("ALTER TABLE article_chunks ADD COLUMN embedding vector(384)")
    else:
        # Fallback when pgvector is not installed (e.g. native Windows PostgreSQL 18.7);
        # Docker Compose uses pgvector/pgvector:pg16 where vector(384) is enabled automatically.
        op.execute("ALTER TABLE article_chunks ADD COLUMN embedding DOUBLE PRECISION[]")
    op.create_index("ix_article_chunks_pmid", "article_chunks", ["pmid"], unique=False)

    # 3. Create agent_runs (AC-13 tool-call audit trace).
    op.create_table(
        "agent_runs",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("topic", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=30), server_default="completed", nullable=False),
        sa.Column(
            "tool_calls_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("final_recommendation", sa.Text(), nullable=True),
        sa.Column("step_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("length(trim(run_id)) > 0", name="ck_agent_runs_run_id_nonempty"),
        sa.CheckConstraint("length(trim(topic)) > 0", name="ck_agent_runs_topic_nonempty"),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'failed', 'timed_out', 'step_limit_reached')",
            name="ck_agent_runs_status",
        ),
        sa.CheckConstraint("step_count >= 0", name="ck_agent_runs_step_count_nonneg"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", name="uq_agent_runs_run_id"),
    )
    op.create_index(
        "ix_agent_runs_user_created_at",
        "agent_runs",
        ["user_id", "created_at"],
        unique=False,
    )
    op.create_index("ix_agent_runs_topic", "agent_runs", ["topic"], unique=False)

    # 4. Create Gold table: topic_year_trends (with UNIQUE NULLS NOT DISTINCT for NULL years).
    op.create_table(
        "topic_year_trends",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("topic_slug", sa.String(length=100), nullable=False),
        sa.Column("publication_year", sa.Integer(), nullable=True),
        sa.Column("article_count", sa.BigInteger(), nullable=False),
        sa.Column("abstract_present_count", sa.BigInteger(), nullable=False),
        sa.Column("sampled_article_count", sa.BigInteger(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(trim(run_id)) > 0",
            name="ck_topic_year_trends_run_id_nonempty",
        ),
        sa.CheckConstraint(
            "length(trim(topic_slug)) > 0",
            name="ck_topic_year_trends_topic_slug_nonempty",
        ),
        sa.CheckConstraint("article_count >= 0", name="ck_topic_year_trends_article_count_nonneg"),
        sa.CheckConstraint(
            "abstract_present_count >= 0",
            name="ck_topic_year_trends_abstract_present_nonneg",
        ),
        sa.CheckConstraint(
            "sampled_article_count >= 0",
            name="ck_topic_year_trends_sampled_nonneg",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute(
        "ALTER TABLE topic_year_trends "
        "ADD CONSTRAINT uq_topic_year_trends_topic_year "
        "UNIQUE NULLS NOT DISTINCT (topic_slug, publication_year)"
    )
    op.create_index(
        "ix_topic_year_trends_topic_year",
        "topic_year_trends",
        ["topic_slug", "publication_year"],
        unique=False,
    )
    op.create_index("ix_topic_year_trends_run_id", "topic_year_trends", ["run_id"], unique=False)

    # 5. Create Gold table: mesh_term_frequency.
    op.create_table(
        "mesh_term_frequency",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("topic_slug", sa.String(length=100), nullable=False),
        sa.Column("descriptor_name", sa.Text(), nullable=False),
        sa.Column("article_count", sa.BigInteger(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(trim(run_id)) > 0",
            name="ck_mesh_term_frequency_run_id_nonempty",
        ),
        sa.CheckConstraint(
            "length(trim(topic_slug)) > 0",
            name="ck_mesh_term_frequency_topic_slug_nonempty",
        ),
        sa.CheckConstraint(
            "length(trim(descriptor_name)) > 0",
            name="ck_mesh_term_frequency_descriptor_nonempty",
        ),
        sa.CheckConstraint(
            "article_count >= 0",
            name="ck_mesh_term_frequency_article_count_nonneg",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "topic_slug",
            "descriptor_name",
            name="uq_mesh_term_frequency_topic_descriptor",
        ),
    )
    op.create_index(
        "ix_mesh_term_frequency_topic_count",
        "mesh_term_frequency",
        ["topic_slug", "article_count"],
        unique=False,
    )
    op.create_index("ix_mesh_term_frequency_run_id", "mesh_term_frequency", ["run_id"], unique=False)

    # 6. Create Gold table: data_quality_results.
    op.create_table(
        "data_quality_results",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("rule_name", sa.String(length=100), nullable=False),
        sa.Column("passed_count", sa.BigInteger(), nullable=False),
        sa.Column("failed_count", sa.BigInteger(), nullable=False),
        sa.Column("total_count", sa.BigInteger(), nullable=False),
        sa.Column("pass_rate", sa.Numeric(precision=7, scale=4), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(trim(run_id)) > 0",
            name="ck_data_quality_results_run_id_nonempty",
        ),
        sa.CheckConstraint(
            "length(trim(rule_name)) > 0",
            name="ck_data_quality_results_rule_name_nonempty",
        ),
        sa.CheckConstraint("passed_count >= 0", name="ck_data_quality_results_passed_nonneg"),
        sa.CheckConstraint("failed_count >= 0", name="ck_data_quality_results_failed_nonneg"),
        sa.CheckConstraint(
            "total_count >= 0 AND passed_count + failed_count = total_count",
            name="ck_data_quality_results_total_reconciles",
        ),
        sa.CheckConstraint(
            "pass_rate >= 0 AND pass_rate <= 100",
            name="ck_data_quality_results_pass_rate_range",
        ),
        sa.CheckConstraint(
            "status IN ('passed', 'warning', 'failed')",
            name="ck_data_quality_results_status",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "run_id",
            "rule_name",
            name="uq_data_quality_results_run_rule",
        ),
    )
    op.create_index("ix_data_quality_results_run_id", "data_quality_results", ["run_id"], unique=False)

    # 7. Create SQL serving view: article_search_view.
    op.execute(
        """
        CREATE OR REPLACE VIEW article_search_view AS
        SELECT
            a.id,
            a.pmid,
            a.title,
            a.abstract AS abstract_text,
            a.journal,
            a.publication_year,
            a.publication_date,
            a.date_precision,
            a.publication_types,
            a.in_embedding_sample,
            a.quality_status,
            a.doi,
            COALESCE(
                (
                    SELECT jsonb_agg(lower(t.gene_name) ORDER BY lower(t.gene_name))
                    FROM article_topics at2
                    JOIN topics t ON t.id = at2.topic_id
                    WHERE at2.article_id = a.id
                ),
                '[]'::jsonb
            ) AS topic_slugs
        FROM articles a
        """
    )


def downgrade() -> None:
    """Revert Gold tables, serving view, agent runs, chunks, and article metadata columns."""
    op.execute("DROP VIEW IF EXISTS article_search_view")

    op.drop_index("ix_data_quality_results_run_id", table_name="data_quality_results")
    op.drop_table("data_quality_results")

    op.drop_index("ix_mesh_term_frequency_run_id", table_name="mesh_term_frequency")
    op.drop_index("ix_mesh_term_frequency_topic_count", table_name="mesh_term_frequency")
    op.drop_table("mesh_term_frequency")

    op.drop_index("ix_topic_year_trends_run_id", table_name="topic_year_trends")
    op.drop_index("ix_topic_year_trends_topic_year", table_name="topic_year_trends")
    op.drop_table("topic_year_trends")

    op.drop_index("ix_agent_runs_topic", table_name="agent_runs")
    op.drop_index("ix_agent_runs_user_created_at", table_name="agent_runs")
    op.drop_table("agent_runs")

    op.drop_index("ix_article_chunks_pmid", table_name="article_chunks")
    op.drop_table("article_chunks")

    op.drop_index("ix_articles_in_embedding_sample", table_name="articles")
    op.drop_index("ix_articles_publication_year", table_name="articles")
    op.drop_constraint("ck_articles_quality_status", "articles", type_="check")
    op.drop_constraint("ck_articles_date_precision", "articles", type_="check")
    op.drop_column("articles", "quality_status")
    op.drop_column("articles", "in_embedding_sample")
    op.drop_column("articles", "publication_types")
    op.drop_column("articles", "date_precision")
    op.drop_column("articles", "publication_year")
