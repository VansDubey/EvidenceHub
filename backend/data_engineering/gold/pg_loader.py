from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Iterable, Sequence

import duckdb
from sqlalchemy.engine import Engine


CANONICAL_TOPICS: tuple[tuple[str, str, str], ...] = (
    ("BRCA1", "Hereditary breast and ovarian cancer", "PubMed BRCA1 gene-disease corpus."),
    ("TP53", "Li-Fraumeni syndrome", "PubMed TP53 gene-disease corpus."),
    ("CFTR", "Cystic fibrosis", "PubMed CFTR gene-disease corpus."),
    ("HBB", "Sickle cell disease", "PubMed HBB gene-disease corpus."),
    ("EGFR", "Non-small cell lung cancer", "PubMed EGFR gene-disease corpus."),
)

LOADED_PG_TABLES: tuple[str, ...] = (
    "topics",
    "articles",
    "mesh_terms",
    "article_topics",
    "topic_year_trends",
    "mesh_term_frequency",
    "data_quality_results",
)


class PGLoadError(ValueError):
    """Raised when Silver/Gold DuckDB outputs cannot be safely loaded into PostgreSQL."""


def _resolve_run_id(
    silver_con: duckdb.DuckDBPyConnection,
    gold_con: duckdb.DuckDBPyConnection,
    requested_run_id: str | None,
) -> str:
    silver_runs = [
        r[0]
        for r in silver_con.execute(
            "SELECT run_id FROM silver_run_summary ORDER BY run_id"
        ).fetchall()
    ]
    gold_runs = [
        r[0]
        for r in gold_con.execute(
            "SELECT DISTINCT run_id FROM data_quality_results ORDER BY run_id"
        ).fetchall()
    ]
    if not silver_runs:
        raise PGLoadError("silver.duckdb has no committed silver_run_summary row.")
    if not gold_runs:
        raise PGLoadError("gold.duckdb has no data_quality_results rows.")
    if requested_run_id is not None:
        if requested_run_id not in silver_runs or requested_run_id not in gold_runs:
            raise PGLoadError(
                f"run_id {requested_run_id!r} not found in both Silver ({silver_runs}) and Gold ({gold_runs})."
            )
        return requested_run_id
    common = sorted(set(silver_runs) & set(gold_runs))
    if len(common) != 1:
        raise PGLoadError(
            f"Expected exactly 1 matching run_id across Silver and Gold; found {common}."
        )
    return common[0]


def _copy_rows(
    pg_cursor: Any,
    table_name: str,
    columns: Sequence[str],
    row_batches: Iterable[Sequence[tuple[Any, ...]]],
) -> int:
    """Stream row batches into a PostgreSQL TEMP staging table via psycopg3 COPY."""
    col_sql = ", ".join(columns)
    total = 0
    with pg_cursor.copy(f"COPY {table_name} ({col_sql}) FROM STDIN") as copy:
        for batch in row_batches:
            for row in batch:
                copy.write_row(row)
                total += 1
    return total


def _iter_duckdb_batches(
    cursor: duckdb.DuckDBPyConnection,
    batch_size: int,
) -> Iterable[list[tuple[Any, ...]]]:
    while True:
        rows = cursor.fetchmany(batch_size)
        if not rows:
            break
        yield rows


def _pg_table_counts(pg_cursor: Any) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in LOADED_PG_TABLES:
        pg_cursor.execute(f"SELECT COUNT(*) FROM {table}")
        counts[table] = int(pg_cursor.fetchone()[0])
    return counts


def load_gold_to_postgres(
    silver_db_path: Path,
    gold_db_path: Path,
    *,
    engine: Engine | None = None,
    run_id: str | None = None,
    cleanup_synthetic: bool = True,
    batch_size: int = 2000,
) -> dict[str, Any]:
    """Idempotently load Silver & Gold DuckDB outputs into PostgreSQL.

    Opens both silver.duckdb and gold.duckdb in strictly read_only=True mode.
    Uses psycopg3 COPY into ON COMMIT DROP temp staging tables followed by
    set-based INSERT ... ON CONFLICT DO UPDATE inside a single PG transaction.
    """
    if batch_size < 1:
        raise PGLoadError("batch_size must be positive.")

    started = time.perf_counter()
    silver_db_path = Path(silver_db_path).resolve()
    gold_db_path = Path(gold_db_path).resolve()
    if not silver_db_path.is_file():
        raise PGLoadError(f"Silver database not found: {silver_db_path}")
    if not gold_db_path.is_file():
        raise PGLoadError(f"Gold database not found: {gold_db_path}")

    if engine is None:
        from app.database import engine as default_engine

        engine = default_engine
    if engine.dialect.name != "postgresql":
        raise PGLoadError(
            f"PG loader requires a PostgreSQL engine (got {engine.dialect.name!r})."
        )

    silver_con = duckdb.connect(str(silver_db_path), read_only=True)
    gold_con = duckdb.connect(str(gold_db_path), read_only=True)
    try:
        active_run_id = _resolve_run_id(silver_con, gold_con, run_id)

        # Build small lookup of PMID -> DOI from read-only Silver (53k strings, ~2 MB).
        doi_by_pmid: dict[str, str | None] = dict(
            silver_con.execute(
                "SELECT pmid, doi FROM articles WHERE run_id = ?",
                [active_run_id],
            ).fetchall()
        )

        raw_conn = engine.raw_connection()
        try:
            with raw_conn.cursor() as cur:
                stage_seconds: dict[str, float] = {}

                # 1. Ensure all 5 canonical topics exist (keep existing rows/IDs intact).
                t0 = time.perf_counter()
                for gene_name, disease_name, description in CANONICAL_TOPICS:
                    cur.execute(
                        """
                        INSERT INTO topics (gene_name, disease_name, description)
                        VALUES (%s, %s, %s)
                        ON CONFLICT (gene_name, disease_name)
                        DO UPDATE SET description = COALESCE(topics.description, EXCLUDED.description)
                        """,
                        (gene_name, disease_name, description),
                    )
                stage_seconds["topics"] = round(time.perf_counter() - t0, 4)

                # 2. Optional cleanup of synthetic TEST-* fixtures (preserve users & topics).
                removed_synthetic = {
                    "dossier_citations": 0,
                    "articles": 0,
                    "mesh_terms": 0,
                }
                if cleanup_synthetic:
                    t0 = time.perf_counter()
                    cur.execute(
                        """
                        DELETE FROM dossier_citations
                        WHERE article_id IN (
                            SELECT id FROM articles WHERE pmid LIKE 'TEST-%'
                        )
                        """
                    )
                    removed_synthetic["dossier_citations"] = cur.rowcount or 0
                    cur.execute("DELETE FROM articles WHERE pmid LIKE 'TEST-%'")
                    removed_synthetic["articles"] = cur.rowcount or 0
                    cur.execute(
                        "DELETE FROM mesh_terms WHERE descriptor_ui LIKE 'TEST-MESH-%'"
                    )
                    removed_synthetic["mesh_terms"] = cur.rowcount or 0
                    stage_seconds["cleanup_synthetic"] = round(
                        time.perf_counter() - t0, 4
                    )

                # 3. Upsert articles via temp staging + COPY.
                t0 = time.perf_counter()
                cur.execute(
                    """
                    CREATE TEMP TABLE _stage_articles (
                        pmid VARCHAR(20) NOT NULL,
                        title TEXT NOT NULL,
                        abstract TEXT,
                        journal TEXT,
                        publication_date DATE,
                        publication_year INTEGER,
                        date_precision VARCHAR(20) NOT NULL,
                        publication_types JSONB NOT NULL,
                        in_embedding_sample BOOLEAN NOT NULL,
                        quality_status VARCHAR(20) NOT NULL,
                        doi VARCHAR(255)
                    ) ON COMMIT DROP
                    """
                )
                art_cursor = gold_con.execute(
                    """
                    SELECT
                        pmid,
                        title,
                        abstract_text,
                        journal,
                        publication_date,
                        publication_year,
                        date_precision,
                        publication_types,
                        in_embedding_sample,
                        quality_status
                    FROM article_search_view
                    WHERE run_id = ?
                    ORDER BY pmid
                    """,
                    [active_run_id],
                )

                def _article_batches() -> Iterable[list[tuple[Any, ...]]]:
                    for chunk in _iter_duckdb_batches(art_cursor, batch_size):
                        yield [
                            (
                                row[0],
                                row[1],
                                row[2],
                                row[3],
                                row[4],
                                row[5],
                                row[6],
                                row[7],
                                row[8],
                                row[9],
                                doi_by_pmid.get(row[0]),
                            )
                            for row in chunk
                        ]

                staged_articles = _copy_rows(
                    cur,
                    "_stage_articles",
                    (
                        "pmid",
                        "title",
                        "abstract",
                        "journal",
                        "publication_date",
                        "publication_year",
                        "date_precision",
                        "publication_types",
                        "in_embedding_sample",
                        "quality_status",
                        "doi",
                    ),
                    _article_batches(),
                )
                cur.execute(
                    """
                    INSERT INTO articles (
                        pmid, title, abstract, journal, publication_date,
                        publication_year, date_precision, publication_types,
                        in_embedding_sample, quality_status, doi
                    )
                    SELECT
                        pmid, title, abstract, journal, publication_date,
                        publication_year, date_precision, publication_types,
                        in_embedding_sample, quality_status, doi
                    FROM _stage_articles
                    ON CONFLICT (pmid) DO UPDATE SET
                        title = EXCLUDED.title,
                        abstract = EXCLUDED.abstract,
                        journal = EXCLUDED.journal,
                        publication_date = EXCLUDED.publication_date,
                        publication_year = EXCLUDED.publication_year,
                        date_precision = EXCLUDED.date_precision,
                        publication_types = EXCLUDED.publication_types,
                        in_embedding_sample = EXCLUDED.in_embedding_sample,
                        quality_status = EXCLUDED.quality_status,
                        doi = EXCLUDED.doi,
                        updated_at = now()
                    """
                )
                stage_seconds["articles"] = round(time.perf_counter() - t0, 4)

                # 4. Upsert distinct mesh_terms from read-only Silver.
                t0 = time.perf_counter()
                cur.execute(
                    """
                    CREATE TEMP TABLE _stage_mesh_terms (
                        descriptor_ui VARCHAR(20) NOT NULL,
                        term TEXT NOT NULL
                    ) ON COMMIT DROP
                    """
                )
                mesh_cursor = silver_con.execute(
                    """
                    SELECT descriptor_ui, MIN(descriptor_name) AS term
                    FROM article_mesh_terms
                    WHERE run_id = ?
                      AND descriptor_ui IS NOT NULL
                      AND length(trim(descriptor_ui)) > 0
                      AND descriptor_name IS NOT NULL
                      AND length(trim(descriptor_name)) > 0
                    GROUP BY descriptor_ui
                    ORDER BY descriptor_ui
                    """,
                    [active_run_id],
                )
                staged_mesh = _copy_rows(
                    cur,
                    "_stage_mesh_terms",
                    ("descriptor_ui", "term"),
                    _iter_duckdb_batches(mesh_cursor, batch_size),
                )
                cur.execute(
                    """
                    INSERT INTO mesh_terms (descriptor_ui, term)
                    SELECT descriptor_ui, term FROM _stage_mesh_terms
                    ON CONFLICT (descriptor_ui) DO UPDATE SET
                        term = EXCLUDED.term
                    """
                )
                stage_seconds["mesh_terms"] = round(time.perf_counter() - t0, 4)

                # 5. Upsert article_topics (all 53,303 links) via temp staging.
                t0 = time.perf_counter()
                cur.execute(
                    """
                    CREATE TEMP TABLE _stage_article_topics (
                        pmid VARCHAR(20) NOT NULL,
                        topic_slug VARCHAR(100) NOT NULL
                    ) ON COMMIT DROP
                    """
                )
                at_cursor = silver_con.execute(
                    """
                    SELECT pmid, topic_key
                    FROM article_topics
                    WHERE run_id = ?
                    ORDER BY pmid, topic_key
                    """,
                    [active_run_id],
                )
                staged_article_topics = _copy_rows(
                    cur,
                    "_stage_article_topics",
                    ("pmid", "topic_slug"),
                    _iter_duckdb_batches(at_cursor, batch_size),
                )
                cur.execute(
                    """
                    INSERT INTO article_topics (article_id, topic_id)
                    SELECT a.id, t.id
                    FROM _stage_article_topics s
                    JOIN articles a ON a.pmid = s.pmid
                    JOIN topics t ON lower(t.gene_name) = lower(s.topic_slug)
                    ON CONFLICT (article_id, topic_id) DO NOTHING
                    """
                )
                stage_seconds["article_topics"] = round(time.perf_counter() - t0, 4)

                # 6. Upsert topic_year_trends (uses UNIQUE NULLS NOT DISTINCT).
                t0 = time.perf_counter()
                cur.execute(
                    """
                    CREATE TEMP TABLE _stage_topic_year_trends (
                        run_id VARCHAR(64) NOT NULL,
                        topic_slug VARCHAR(100) NOT NULL,
                        publication_year INTEGER,
                        article_count BIGINT NOT NULL,
                        abstract_present_count BIGINT NOT NULL,
                        sampled_article_count BIGINT NOT NULL
                    ) ON COMMIT DROP
                    """
                )
                tyt_cursor = gold_con.execute(
                    """
                    SELECT
                        run_id,
                        topic_slug,
                        publication_year,
                        article_count,
                        abstract_present_count,
                        sampled_article_count
                    FROM topic_year_trends
                    WHERE run_id = ?
                    ORDER BY topic_slug, publication_year NULLS LAST
                    """,
                    [active_run_id],
                )
                staged_trends = _copy_rows(
                    cur,
                    "_stage_topic_year_trends",
                    (
                        "run_id",
                        "topic_slug",
                        "publication_year",
                        "article_count",
                        "abstract_present_count",
                        "sampled_article_count",
                    ),
                    _iter_duckdb_batches(tyt_cursor, batch_size),
                )
                cur.execute(
                    """
                    INSERT INTO topic_year_trends (
                        run_id, topic_slug, publication_year,
                        article_count, abstract_present_count, sampled_article_count
                    )
                    SELECT
                        run_id, topic_slug, publication_year,
                        article_count, abstract_present_count, sampled_article_count
                    FROM _stage_topic_year_trends
                    ON CONFLICT (topic_slug, publication_year) DO UPDATE SET
                        run_id = EXCLUDED.run_id,
                        article_count = EXCLUDED.article_count,
                        abstract_present_count = EXCLUDED.abstract_present_count,
                        sampled_article_count = EXCLUDED.sampled_article_count,
                        updated_at = now()
                    """
                )
                stage_seconds["topic_year_trends"] = round(time.perf_counter() - t0, 4)

                # 7. Upsert mesh_term_frequency.
                t0 = time.perf_counter()
                cur.execute(
                    """
                    CREATE TEMP TABLE _stage_mesh_term_frequency (
                        run_id VARCHAR(64) NOT NULL,
                        topic_slug VARCHAR(100) NOT NULL,
                        descriptor_name TEXT NOT NULL,
                        article_count BIGINT NOT NULL
                    ) ON COMMIT DROP
                    """
                )
                mtf_cursor = gold_con.execute(
                    """
                    SELECT run_id, topic_slug, descriptor_name, article_count
                    FROM mesh_term_frequency
                    WHERE run_id = ?
                    ORDER BY topic_slug, descriptor_name
                    """,
                    [active_run_id],
                )
                staged_mtf = _copy_rows(
                    cur,
                    "_stage_mesh_term_frequency",
                    ("run_id", "topic_slug", "descriptor_name", "article_count"),
                    _iter_duckdb_batches(mtf_cursor, batch_size),
                )
                cur.execute(
                    """
                    INSERT INTO mesh_term_frequency (
                        run_id, topic_slug, descriptor_name, article_count
                    )
                    SELECT run_id, topic_slug, descriptor_name, article_count
                    FROM _stage_mesh_term_frequency
                    ON CONFLICT (topic_slug, descriptor_name) DO UPDATE SET
                        run_id = EXCLUDED.run_id,
                        article_count = EXCLUDED.article_count,
                        updated_at = now()
                    """
                )
                stage_seconds["mesh_term_frequency"] = round(
                    time.perf_counter() - t0, 4
                )

                # 8. Upsert data_quality_results (all 7 rules).
                t0 = time.perf_counter()
                cur.execute(
                    """
                    CREATE TEMP TABLE _stage_data_quality_results (
                        run_id VARCHAR(64) NOT NULL,
                        rule_name VARCHAR(100) NOT NULL,
                        passed_count BIGINT NOT NULL,
                        failed_count BIGINT NOT NULL,
                        total_count BIGINT NOT NULL,
                        pass_rate NUMERIC(7, 4) NOT NULL,
                        status VARCHAR(20) NOT NULL
                    ) ON COMMIT DROP
                    """
                )
                dq_cursor = gold_con.execute(
                    """
                    SELECT
                        run_id, rule_name, passed_count, failed_count,
                        total_count, pass_rate, status
                    FROM data_quality_results
                    WHERE run_id = ?
                    ORDER BY rule_name
                    """,
                    [active_run_id],
                )
                staged_dq = _copy_rows(
                    cur,
                    "_stage_data_quality_results",
                    (
                        "run_id",
                        "rule_name",
                        "passed_count",
                        "failed_count",
                        "total_count",
                        "pass_rate",
                        "status",
                    ),
                    _iter_duckdb_batches(dq_cursor, batch_size),
                )
                cur.execute(
                    """
                    INSERT INTO data_quality_results (
                        run_id, rule_name, passed_count, failed_count,
                        total_count, pass_rate, status
                    )
                    SELECT
                        run_id, rule_name, passed_count, failed_count,
                        total_count, pass_rate, status
                    FROM _stage_data_quality_results
                    ON CONFLICT (run_id, rule_name) DO UPDATE SET
                        passed_count = EXCLUDED.passed_count,
                        failed_count = EXCLUDED.failed_count,
                        total_count = EXCLUDED.total_count,
                        pass_rate = EXCLUDED.pass_rate,
                        status = EXCLUDED.status,
                        updated_at = now()
                    """
                )
                stage_seconds["data_quality_results"] = round(
                    time.perf_counter() - t0, 4
                )

                raw_conn.commit()
                table_counts = _pg_table_counts(cur)
                cur.execute(
                    "SELECT COUNT(*) FROM articles WHERE in_embedding_sample = true"
                )
                sampled_pg = int(cur.fetchone()[0])

            return {
                "run_id": active_run_id,
                "removed_synthetic": removed_synthetic,
                "staged_rows": {
                    "articles": staged_articles,
                    "mesh_terms": staged_mesh,
                    "article_topics": staged_article_topics,
                    "topic_year_trends": staged_trends,
                    "mesh_term_frequency": staged_mtf,
                    "data_quality_results": staged_dq,
                },
                "pg_table_counts": table_counts,
                "pg_articles_in_embedding_sample": sampled_pg,
                "stage_seconds": stage_seconds,
                "elapsed_seconds": round(time.perf_counter() - started, 3),
            }
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            raw_conn.close()
    finally:
        gold_con.close()
        silver_con.close()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Idempotently load Silver/Gold DuckDB outputs into PostgreSQL."
    )
    parser.add_argument(
        "silver_db",
        type=Path,
        help="Path to silver.duckdb (opened strictly read-only).",
    )
    parser.add_argument(
        "gold_db",
        type=Path,
        help="Path to gold.duckdb (opened strictly read-only).",
    )
    parser.add_argument(
        "--run-id",
        help="Optional run_id if DuckDB databases contain multiple runs.",
    )
    parser.add_argument(
        "--keep-synthetic",
        action="store_true",
        help="Do not delete synthetic TEST-* seed fixtures before loading.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=2000,
        help="DuckDB fetch batch size streamed into PostgreSQL COPY (default: 2000).",
    )
    args = parser.parse_args(argv)
    try:
        result = load_gold_to_postgres(
            args.silver_db,
            args.gold_db,
            run_id=args.run_id,
            cleanup_synthetic=not args.keep_synthetic,
            batch_size=args.batch_size,
        )
    except (PGLoadError, OSError, duckdb.Error) as error:
        print(f"PostgreSQL load failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
