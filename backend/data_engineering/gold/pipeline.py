from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any, Sequence

import duckdb


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
RAW_DATA_ROOT = (REPOSITORY_ROOT / "data" / "raw").resolve()
SILVER_DATA_ROOT = (REPOSITORY_ROOT / "data" / "silver").resolve()
DEFAULT_GOLD_ROOT = REPOSITORY_ROOT / "data" / "gold" / "pubmed"

GOLD_TABLES = (
    "topic_year_trends",
    "article_search_view",
    "mesh_term_frequency",
    "data_quality_results",
)


class GoldRunError(ValueError):
    """Raised when a Silver database cannot be safely transformed into Gold."""


def _validate_output_location(silver_db_path: Path, destination: Path) -> Path:
    resolved = Path(destination).resolve()
    silver_dir = silver_db_path.resolve().parent
    for forbidden in (RAW_DATA_ROOT, SILVER_DATA_ROOT, silver_dir):
        if resolved == forbidden or forbidden in resolved.parents:
            raise GoldRunError(
                f"Gold output directory {resolved} cannot target raw or Silver data."
            )
    return resolved


def _create_schema(connection: duckdb.DuckDBPyConnection) -> None:
    statements = (
        """CREATE TABLE IF NOT EXISTS topic_year_trends (
            run_id VARCHAR NOT NULL,
            topic_slug VARCHAR NOT NULL,
            publication_year INTEGER,
            article_count BIGINT NOT NULL,
            abstract_present_count BIGINT NOT NULL,
            sampled_article_count BIGINT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS article_search_view (
            run_id VARCHAR NOT NULL,
            pmid VARCHAR NOT NULL,
            title VARCHAR,
            abstract_text VARCHAR,
            journal VARCHAR,
            publication_year INTEGER,
            publication_date DATE,
            date_precision VARCHAR NOT NULL,
            primary_topic VARCHAR NOT NULL,
            topic_slugs VARCHAR NOT NULL,
            publication_types VARCHAR NOT NULL,
            mesh_terms VARCHAR NOT NULL,
            in_embedding_sample BOOLEAN NOT NULL,
            quality_status VARCHAR NOT NULL,
            PRIMARY KEY (run_id, pmid)
        )""",
        """CREATE TABLE IF NOT EXISTS mesh_term_frequency (
            run_id VARCHAR NOT NULL,
            topic_slug VARCHAR NOT NULL,
            descriptor_name VARCHAR NOT NULL,
            article_count BIGINT NOT NULL,
            PRIMARY KEY (run_id, topic_slug, descriptor_name)
        )""",
        """CREATE TABLE IF NOT EXISTS data_quality_results (
            run_id VARCHAR NOT NULL,
            rule_name VARCHAR NOT NULL,
            passed_count BIGINT NOT NULL,
            failed_count BIGINT NOT NULL,
            total_count BIGINT NOT NULL,
            pass_rate DOUBLE NOT NULL,
            status VARCHAR NOT NULL,
            PRIMARY KEY (run_id, rule_name)
        )""",
    )
    for statement in statements:
        connection.execute(statement)


def _delete_run_rows(connection: duckdb.DuckDBPyConnection, run_id: str) -> None:
    for table in GOLD_TABLES:
        connection.execute(f"DELETE FROM {table} WHERE run_id = ?", [run_id])


def _resolve_run_id(
    connection: duckdb.DuckDBPyConnection,
    requested_run_id: str | None,
) -> str:
    rows = connection.execute(
        "SELECT run_id FROM silver.silver_run_summary ORDER BY run_id"
    ).fetchall()
    if not rows:
        raise GoldRunError(
            "Silver database has no committed silver_run_summary row."
        )
    available = [row[0] for row in rows]
    if requested_run_id is not None:
        if requested_run_id not in available:
            raise GoldRunError(
                f"Requested run_id {requested_run_id!r} not found in "
                f"silver_run_summary (available: {available})."
            )
        return requested_run_id
    if len(available) != 1:
        raise GoldRunError(
            f"Silver database contains multiple runs ({available}); "
            "specify --run-id explicitly."
        )
    return available[0]


def _quote_sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def run_gold(
    silver_db_path: Path,
    *,
    output_dir: Path | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Build Gold tables in gold.duckdb from a read-only Silver DuckDB database."""
    started = time.perf_counter()
    silver_db_path = Path(silver_db_path).resolve()
    if not silver_db_path.is_file():
        raise GoldRunError(f"Silver database not found: {silver_db_path}")

    # Peek run_id in read-only mode so we can resolve the default output folder.
    peek_con = duckdb.connect(str(silver_db_path), read_only=True)
    try:
        rows = peek_con.execute(
            "SELECT run_id FROM silver_run_summary ORDER BY run_id"
        ).fetchall()
    except duckdb.Error as error:
        raise GoldRunError(
            f"Cannot read silver_run_summary from {silver_db_path}: {error}"
        ) from error
    finally:
        peek_con.close()

    if not rows:
        raise GoldRunError("Silver database has no committed silver_run_summary row.")
    available_runs = [row[0] for row in rows]
    resolved_run_id = run_id if run_id is not None else (
        available_runs[0] if len(available_runs) == 1 else None
    )
    if resolved_run_id is None or resolved_run_id not in available_runs:
        raise GoldRunError(
            f"Unable to select run_id (requested={run_id!r}, available={available_runs})."
        )

    destination = (
        Path(output_dir) if output_dir else (DEFAULT_GOLD_ROOT / resolved_run_id)
    )
    destination = _validate_output_location(silver_db_path, destination)
    destination.mkdir(parents=True, exist_ok=True)
    gold_db_path = destination / "gold.duckdb"

    connection = duckdb.connect(str(gold_db_path))
    attached = False
    try:
        _create_schema(connection)
        attach_path = _quote_sql_literal(silver_db_path.as_posix())
        connection.execute(f"ATTACH {attach_path} AS silver (READ_ONLY)")
        attached = True

        # Re-verify run_id through the attached read-only catalog.
        active_run_id = _resolve_run_id(connection, resolved_run_id)

        connection.execute("BEGIN TRANSACTION")
        try:
            _delete_run_rows(connection, active_run_id)

            # 1. topic_year_trends
            connection.execute(
                """
                INSERT INTO topic_year_trends (
                    run_id,
                    topic_slug,
                    publication_year,
                    article_count,
                    abstract_present_count,
                    sampled_article_count
                )
                SELECT
                    t.run_id,
                    t.topic_key AS topic_slug,
                    a.publication_year,
                    COUNT(DISTINCT t.pmid) AS article_count,
                    COUNT(DISTINCT CASE WHEN a.text_use_eligible THEN t.pmid END) AS abstract_present_count,
                    COUNT(DISTINCT CASE WHEN s.pmid IS NOT NULL THEN t.pmid END) AS sampled_article_count
                FROM silver.article_topics t
                JOIN silver.articles a
                  ON a.run_id = t.run_id AND a.pmid = t.pmid
                LEFT JOIN silver.embedding_sample_pmids s
                  ON s.run_id = t.run_id AND s.pmid = t.pmid
                WHERE t.run_id = ?
                GROUP BY t.run_id, t.topic_key, a.publication_year
                ORDER BY t.topic_key, a.publication_year NULLS LAST
                """,
                [active_run_id],
            )

            # 2. article_search_view
            connection.execute(
                """
                WITH topic_agg AS (
                    SELECT
                        run_id,
                        pmid,
                        MIN(topic_key) AS primary_topic,
                        to_json(list(topic_key ORDER BY topic_key)) AS topic_slugs
                    FROM silver.article_topics
                    WHERE run_id = ?
                    GROUP BY run_id, pmid
                ),
                pubtype_agg AS (
                    SELECT
                        run_id,
                        pmid,
                        to_json(list(DISTINCT name ORDER BY name)) AS publication_types
                    FROM silver.article_publication_types
                    WHERE run_id = ? AND name IS NOT NULL AND length(trim(name)) > 0
                    GROUP BY run_id, pmid
                ),
                mesh_agg AS (
                    SELECT
                        run_id,
                        pmid,
                        to_json(list(DISTINCT descriptor_name ORDER BY descriptor_name)) AS mesh_terms
                    FROM silver.article_mesh_terms
                    WHERE run_id = ? AND descriptor_name IS NOT NULL AND length(trim(descriptor_name)) > 0
                    GROUP BY run_id, pmid
                ),
                sample_set AS (
                    SELECT DISTINCT run_id, pmid
                    FROM silver.embedding_sample_pmids
                    WHERE run_id = ?
                )
                INSERT INTO article_search_view (
                    run_id,
                    pmid,
                    title,
                    abstract_text,
                    journal,
                    publication_year,
                    publication_date,
                    date_precision,
                    primary_topic,
                    topic_slugs,
                    publication_types,
                    mesh_terms,
                    in_embedding_sample,
                    quality_status
                )
                SELECT
                    a.run_id,
                    a.pmid,
                    a.title,
                    a.abstract_text,
                    a.journal_title AS journal,
                    a.publication_year,
                    a.publication_date,
                    a.date_precision,
                    COALESCE(ta.primary_topic, 'unknown') AS primary_topic,
                    COALESCE(CAST(ta.topic_slugs AS VARCHAR), '[]') AS topic_slugs,
                    COALESCE(CAST(pa.publication_types AS VARCHAR), '[]') AS publication_types,
                    COALESCE(CAST(ma.mesh_terms AS VARCHAR), '[]') AS mesh_terms,
                    (ss.pmid IS NOT NULL) AS in_embedding_sample,
                    COALESCE(qr.overall_status, 'unknown') AS quality_status
                FROM silver.articles a
                LEFT JOIN topic_agg ta
                  ON ta.run_id = a.run_id AND ta.pmid = a.pmid
                LEFT JOIN pubtype_agg pa
                  ON pa.run_id = a.run_id AND pa.pmid = a.pmid
                LEFT JOIN mesh_agg ma
                  ON ma.run_id = a.run_id AND ma.pmid = a.pmid
                LEFT JOIN sample_set ss
                  ON ss.run_id = a.run_id AND ss.pmid = a.pmid
                LEFT JOIN silver.quality_results qr
                  ON qr.run_id = a.run_id AND qr.pmid = a.pmid
                WHERE a.run_id = ?
                ORDER BY a.pmid
                """,
                [active_run_id, active_run_id, active_run_id, active_run_id, active_run_id],
            )

            # 3. mesh_term_frequency
            connection.execute(
                """
                INSERT INTO mesh_term_frequency (
                    run_id,
                    topic_slug,
                    descriptor_name,
                    article_count
                )
                SELECT
                    t.run_id,
                    t.topic_key AS topic_slug,
                    m.descriptor_name,
                    COUNT(DISTINCT m.pmid) AS article_count
                FROM silver.article_topics t
                JOIN silver.article_mesh_terms m
                  ON m.run_id = t.run_id AND m.pmid = t.pmid
                WHERE t.run_id = ?
                  AND m.descriptor_name IS NOT NULL
                  AND length(trim(m.descriptor_name)) > 0
                GROUP BY t.run_id, t.topic_key, m.descriptor_name
                ORDER BY t.topic_key, article_count DESC, m.descriptor_name
                """,
                [active_run_id],
            )

            # 4. data_quality_results
            connection.execute(
                """
                INSERT INTO data_quality_results (
                    run_id,
                    rule_name,
                    passed_count,
                    failed_count,
                    total_count,
                    pass_rate,
                    status
                )
                SELECT
                    run_id,
                    rule_name,
                    SUM(CASE WHEN passed THEN 1 ELSE 0 END) AS passed_count,
                    SUM(CASE WHEN NOT passed THEN 1 ELSE 0 END) AS failed_count,
                    COUNT(*) AS total_count,
                    ROUND(SUM(CASE WHEN passed THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 4) AS pass_rate,
                    CASE
                        WHEN SUM(CASE WHEN NOT passed THEN 1 ELSE 0 END) = 0 THEN 'passed'
                        ELSE 'warning'
                    END AS status
                FROM silver.quality_rule_results
                WHERE run_id = ?
                GROUP BY run_id, rule_name
                ORDER BY rule_name
                """,
                [active_run_id],
            )

            # Reconciliation checks before commit
            silver_articles = int(
                connection.execute(
                    "SELECT COUNT(*) FROM silver.articles WHERE run_id = ?",
                    [active_run_id],
                ).fetchone()[0]
            )
            gold_articles = int(
                connection.execute(
                    "SELECT COUNT(*) FROM article_search_view WHERE run_id = ?",
                    [active_run_id],
                ).fetchone()[0]
            )
            if gold_articles != silver_articles:
                raise GoldRunError(
                    f"article_search_view count ({gold_articles}) != "
                    f"silver.articles count ({silver_articles})."
                )
            bad_dq = int(
                connection.execute(
                    """SELECT COUNT(*) FROM data_quality_results
                    WHERE run_id = ? AND (passed_count + failed_count != total_count OR total_count != ?)""",
                    [active_run_id, silver_articles],
                ).fetchone()[0]
            )
            if bad_dq:
                raise GoldRunError(
                    "data_quality_results counts do not reconcile to article count."
                )

            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise

        summary = _build_summary(connection, active_run_id, gold_db_path, started)
        return summary
    finally:
        if attached:
            try:
                connection.execute("DETACH silver")
            except duckdb.Error:
                pass
        connection.close()


def _build_summary(
    connection: duckdb.DuckDBPyConnection,
    run_id: str,
    gold_db_path: Path,
    started: float,
) -> dict[str, Any]:
    row_counts = {
        table: int(
            connection.execute(
                f"SELECT COUNT(*) FROM {table} WHERE run_id = ?",
                [run_id],
            ).fetchone()[0]
        )
        for table in GOLD_TABLES
    }
    distinct_pmids = int(
        connection.execute(
            "SELECT COUNT(DISTINCT pmid) FROM article_search_view WHERE run_id = ?",
            [run_id],
        ).fetchone()[0]
    )
    sampled_total = int(
        connection.execute(
            "SELECT COUNT(*) FROM article_search_view WHERE run_id = ? AND in_embedding_sample",
            [run_id],
        ).fetchone()[0]
    )
    topic_trend_totals = {
        topic: {
            "article_count_sum": int(total),
            "abstract_present_sum": int(abstract_sum),
            "sampled_sum": int(sampled_sum),
            "null_year_articles": int(null_yr),
            "distinct_years": int(yrs),
        }
        for topic, total, abstract_sum, sampled_sum, null_yr, yrs in connection.execute(
            """
            SELECT
                topic_slug,
                SUM(article_count),
                SUM(abstract_present_count),
                SUM(sampled_article_count),
                SUM(CASE WHEN publication_year IS NULL THEN article_count ELSE 0 END),
                COUNT(DISTINCT publication_year)
            FROM topic_year_trends
            WHERE run_id = ?
            GROUP BY topic_slug
            ORDER BY topic_slug
            """,
            [run_id],
        ).fetchall()
    }
    dq_rows = [
        {
            "rule_name": rule,
            "passed_count": int(passed),
            "failed_count": int(failed),
            "total_count": int(total),
            "pass_rate": float(rate),
            "status": status,
        }
        for rule, passed, failed, total, rate, status in connection.execute(
            """
            SELECT rule_name, passed_count, failed_count, total_count, pass_rate, status
            FROM data_quality_results
            WHERE run_id = ?
            ORDER BY rule_name
            """,
            [run_id],
        ).fetchall()
    ]
    return {
        "run_id": run_id,
        "database_path": str(gold_db_path),
        "table_row_counts": row_counts,
        "article_search_view_distinct_pmids": distinct_pmids,
        "article_search_view_in_embedding_sample": sampled_total,
        "topic_year_trends_by_topic": topic_trend_totals,
        "data_quality_results": dq_rows,
        "elapsed_seconds": round(time.perf_counter() - started, 3),
    }


def gold_table_digests(database_path: Path) -> dict[str, str]:
    """Hash every Gold table deterministically for idempotency checks."""
    connection = duckdb.connect(str(database_path), read_only=True)
    try:
        digests: dict[str, str] = {}
        for table in GOLD_TABLES:
            cursor = connection.execute(f"SELECT * FROM {table} ORDER BY ALL")
            digest = hashlib.sha256()
            while rows := cursor.fetchmany(500):
                for row in rows:
                    encoded = json.dumps(
                        row,
                        default=str,
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ).encode("utf-8")
                    digest.update(encoded)
                    digest.update(b"\n")
            digests[table] = digest.hexdigest()
        return digests
    finally:
        connection.close()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build local DuckDB Gold serving tables from a read-only Silver database."
    )
    parser.add_argument(
        "silver_db",
        type=Path,
        help="Path to silver.duckdb (opened strictly read-only).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Output directory (default: data/gold/pubmed/<run_id>).",
    )
    parser.add_argument(
        "--run-id",
        help="Optional run_id when silver.duckdb contains multiple runs.",
    )
    args = parser.parse_args(argv)
    try:
        result = run_gold(
            args.silver_db,
            output_dir=args.output_dir,
            run_id=args.run_id,
        )
    except (GoldRunError, OSError, duckdb.Error) as error:
        print(f"Gold run failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
