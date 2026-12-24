from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Mapping, Sequence

import duckdb

from data_engineering.bronze.inventory import BronzeInventory, build_inventory
from data_engineering.bronze.validation import validate_bronze_run
from data_engineering.pubmed.parser import (
    PubMedArticleRecord,
    PubMedDate,
    PubMedParseError,
    parse_efetch_xml_with_issues,
)

from .normalize import (
    choose_primary_date,
    normalize_doi,
    normalize_text,
    parse_pubmed_date,
)
from .quality import evaluate_quality_rules, is_text_use_eligible, issue_payload
from .sample import (
    SampleSelection,
    sample_manifest,
    select_embedding_sample,
    write_sample_manifest,
)


DEFAULT_SAMPLE_SEED = "evidencehub-ec27-09-v1"
EXPECTED_ABSTRACT_TOPICS = {"hbb": 237, "tp53": 884}
REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
RAW_DATA_ROOT = (REPOSITORY_ROOT / "data" / "raw" / "pubmed").resolve()
DEFAULT_SILVER_ROOT = (
    REPOSITORY_ROOT / "data" / "silver" / "pubmed"
)
TABLES = (
    "silver_run_summary",
    "articles",
    "article_dates",
    "article_authors",
    "article_abstract_sections",
    "article_publication_types",
    "article_topics",
    "article_mesh_terms",
    "quality_results",
    "quality_rule_results",
    "quality_issues",
    "embedding_sample_pmids",
)


class SilverRunError(ValueError):
    """Raised when a Bronze run cannot be safely transformed into Silver."""


class SilverSnapshotMismatch(SilverRunError):
    def __init__(self, topic: str, expected: int, actual: int):
        self.topic = topic
        self.expected = expected
        self.actual = actual
        super().__init__(
            f"{topic.upper()} abstract-bearing PMID count is {actual}; "
            f"expected {expected}. Silver output was not committed."
        )


def _peak_process_working_set_bytes() -> int:
    if os.name == "nt":
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t),
            ]

        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        psapi = ctypes.WinDLL("psapi.dll")
        get_process_memory_info = psapi.GetProcessMemoryInfo
        get_process_memory_info.argtypes = (
            wintypes.HANDLE,
            ctypes.POINTER(ProcessMemoryCounters),
            wintypes.DWORD,
        )
        get_process_memory_info.restype = wintypes.BOOL
        process_handle = ctypes.windll.kernel32.GetCurrentProcess()
        if not get_process_memory_info(
            process_handle,
            ctypes.byref(counters),
            counters.cb,
        ):
            raise ctypes.WinError()
        return int(counters.PeakWorkingSetSize)

    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(peak if sys.platform == "darwin" else peak * 1024)


def _create_schema(connection: duckdb.DuckDBPyConnection) -> None:
    statements = (
        """CREATE TABLE IF NOT EXISTS silver_run_summary (
            run_id VARCHAR PRIMARY KEY,
            configuration_fingerprint VARCHAR,
            source_manifest_sha256 VARCHAR,
            article_count BIGINT NOT NULL,
            valid_article_count BIGINT NOT NULL,
            flagged_article_count BIGINT NOT NULL,
            article_topic_count BIGINT NOT NULL,
            orphan_topic_link_count BIGINT NOT NULL,
            abstract_status_counts_json VARCHAR NOT NULL,
            date_precision_counts_json VARCHAR NOT NULL,
            topic_counts_json VARCHAR NOT NULL,
            quality_rule_counts_json VARCHAR NOT NULL,
            sample_id VARCHAR NOT NULL,
            sample_checksum VARCHAR NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS articles (
            run_id VARCHAR NOT NULL,
            pmid VARCHAR NOT NULL,
            source_run_id VARCHAR NOT NULL,
            source_batch_id VARCHAR NOT NULL,
            title_raw VARCHAR,
            title VARCHAR,
            abstract_raw VARCHAR,
            abstract_text VARCHAR,
            abstract_status VARCHAR NOT NULL,
            journal_title_raw VARCHAR,
            journal_title VARCHAR,
            book_title_raw VARCHAR,
            book_title VARCHAR,
            doi_raw VARCHAR,
            doi VARCHAR,
            primary_date_source VARCHAR NOT NULL,
            primary_date_raw_text VARCHAR,
            publication_year INTEGER,
            publication_month INTEGER,
            publication_day INTEGER,
            date_precision VARCHAR NOT NULL,
            publication_date DATE,
            year_in_range BOOLEAN,
            text_use_eligible BOOLEAN NOT NULL,
            PRIMARY KEY (run_id, pmid)
        )""",
        """CREATE TABLE IF NOT EXISTS article_dates (
            run_id VARCHAR NOT NULL,
            pmid VARCHAR NOT NULL,
            date_index INTEGER NOT NULL,
            source_batch_id VARCHAR NOT NULL,
            date_source VARCHAR NOT NULL,
            raw_text VARCHAR,
            raw_year VARCHAR,
            raw_month VARCHAR,
            raw_day VARCHAR,
            raw_season VARCHAR,
            raw_medline_date VARCHAR,
            publication_year INTEGER,
            publication_month INTEGER,
            publication_day INTEGER,
            date_precision VARCHAR NOT NULL,
            publication_date DATE,
            year_in_range BOOLEAN,
            PRIMARY KEY (run_id, pmid, date_index)
        )""",
        """CREATE TABLE IF NOT EXISTS article_authors (
            run_id VARCHAR NOT NULL,
            pmid VARCHAR NOT NULL,
            author_index INTEGER NOT NULL,
            source_batch_id VARCHAR NOT NULL,
            last_name VARCHAR,
            fore_name VARCHAR,
            initials VARCHAR,
            suffix VARCHAR,
            collective_name VARCHAR,
            identifiers_json VARCHAR NOT NULL,
            PRIMARY KEY (run_id, pmid, author_index)
        )""",
        """CREATE TABLE IF NOT EXISTS article_abstract_sections (
            run_id VARCHAR NOT NULL,
            pmid VARCHAR NOT NULL,
            section_index INTEGER NOT NULL,
            source_batch_id VARCHAR NOT NULL,
            label VARCHAR,
            category VARCHAR,
            text VARCHAR NOT NULL,
            PRIMARY KEY (run_id, pmid, section_index)
        )""",
        """CREATE TABLE IF NOT EXISTS article_publication_types (
            run_id VARCHAR NOT NULL,
            pmid VARCHAR NOT NULL,
            publication_type_index INTEGER NOT NULL,
            source_batch_id VARCHAR NOT NULL,
            ui VARCHAR,
            name VARCHAR,
            major_topic VARCHAR,
            PRIMARY KEY (run_id, pmid, publication_type_index)
        )""",
        """CREATE TABLE IF NOT EXISTS article_topics (
            run_id VARCHAR NOT NULL,
            pmid VARCHAR NOT NULL,
            topic_key VARCHAR NOT NULL,
            PRIMARY KEY (run_id, pmid, topic_key)
        )""",
        """CREATE TABLE IF NOT EXISTS article_mesh_terms (
            run_id VARCHAR NOT NULL,
            pmid VARCHAR NOT NULL,
            source_batch_id VARCHAR NOT NULL,
            descriptor_ui VARCHAR NOT NULL,
            descriptor_name VARCHAR NOT NULL,
            major_topic VARCHAR,
            qualifiers_json VARCHAR NOT NULL,
            PRIMARY KEY (run_id, pmid, descriptor_ui)
        )""",
        """CREATE TABLE IF NOT EXISTS quality_results (
            run_id VARCHAR NOT NULL,
            pmid VARCHAR NOT NULL,
            source_batch_id VARCHAR NOT NULL,
            overall_status VARCHAR NOT NULL,
            failed_rule_count INTEGER NOT NULL,
            failed_rules_json VARCHAR NOT NULL,
            text_use_eligible BOOLEAN NOT NULL,
            PRIMARY KEY (run_id, pmid)
        )""",
        """CREATE TABLE IF NOT EXISTS quality_rule_results (
            run_id VARCHAR NOT NULL,
            pmid VARCHAR NOT NULL,
            source_batch_id VARCHAR NOT NULL,
            rule_name VARCHAR NOT NULL,
            passed BOOLEAN NOT NULL,
            observed VARCHAR NOT NULL,
            expected VARCHAR NOT NULL,
            category VARCHAR NOT NULL,
            PRIMARY KEY (run_id, pmid, rule_name)
        )""",
        """CREATE TABLE IF NOT EXISTS quality_issues (
            issue_id VARCHAR PRIMARY KEY,
            run_id VARCHAR NOT NULL,
            pmid VARCHAR,
            source_batch_id VARCHAR,
            record_index INTEGER,
            issue_code VARCHAR NOT NULL,
            category VARCHAR NOT NULL,
            message VARCHAR NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS embedding_sample_pmids (
            run_id VARCHAR NOT NULL,
            sample_id VARCHAR NOT NULL,
            pmid VARCHAR NOT NULL,
            sample_rank INTEGER NOT NULL,
            PRIMARY KEY (run_id, sample_id, pmid)
        )""",
    )
    for statement in statements:
        connection.execute(statement)


def _read_topics(path: Path) -> dict[str, set[str]]:
    topics: dict[str, set[str]] = {}
    try:
        source = path.open("r", encoding="utf-8")
    except OSError as error:
        raise SilverRunError(
            f"Cannot read the Bronze topic map ({type(error).__name__})."
        ) from error
    with source:
        for line_number, line in enumerate(source, start=1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise SilverRunError(
                    f"Topic-map line {line_number} is not valid JSON."
                ) from error
            pmid = row.get("pmid") if isinstance(row, dict) else None
            topic_keys = row.get("topic_keys") if isinstance(row, dict) else None
            if (
                not isinstance(pmid, str)
                or not pmid.isdigit()
                or not isinstance(topic_keys, list)
                or any(not isinstance(key, str) or not key for key in topic_keys)
            ):
                raise SilverRunError(
                    f"Topic-map line {line_number} has invalid PMID/topic keys."
                )
            topics.setdefault(pmid, set()).update(
                topic_key.casefold() for topic_key in topic_keys
            )
    return topics


def topic_link_rows(
    run_id: str,
    topics_by_pmid: Mapping[str, set[str]],
    article_pmids: set[str],
) -> tuple[tuple[tuple[str, str, str], ...], tuple[tuple[str, str], ...]]:
    links = tuple(
        (run_id, pmid, topic)
        for pmid in sorted(topics_by_pmid)
        if pmid in article_pmids
        for topic in sorted(topics_by_pmid[pmid])
    )
    orphans = tuple(
        (pmid, topic)
        for pmid in sorted(topics_by_pmid)
        if pmid not in article_pmids
        for topic in sorted(topics_by_pmid[pmid])
    )
    return links, orphans


def _source_metadata(run_dir: Path) -> tuple[dict[str, Any], dict[str, int]]:
    try:
        manifest = json.loads(
            (run_dir / "manifest.json").read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError) as error:
        raise SilverRunError(
            f"Cannot read acquisition manifest ({type(error).__name__})."
        ) from error
    if not isinstance(manifest, dict):
        raise SilverRunError("Acquisition manifest must be a JSON object.")
    counts = manifest.get("counts")
    topics = manifest.get("topics")
    if not isinstance(counts, dict) or not isinstance(topics, dict):
        raise SilverRunError("Manifest counts/topics sections are invalid.")
    expected_topic_counts = {}
    for topic, topic_state in topics.items():
        if not isinstance(topic, str) or not isinstance(topic_state, dict):
            continue
        expected = topic_state.get("retrieved_unique_pmids")
        if isinstance(expected, int) and not isinstance(expected, bool):
            expected_topic_counts[topic.casefold()] = expected
    return manifest, expected_topic_counts


def _safe_batch_path(run_dir: Path, relative_path: str) -> Path:
    candidate = (run_dir / relative_path).resolve()
    if run_dir.resolve() not in candidate.parents or not candidate.is_file():
        raise SilverRunError(
            f"Validated batch path is absent or escapes its run: {relative_path}"
        )
    return candidate


def _validate_output_location(run_dir: Path, destination: Path) -> Path:
    resolved = destination.resolve()
    if resolved == run_dir or run_dir in resolved.parents:
        raise SilverRunError("Silver output must not be inside the Bronze run.")
    if resolved == RAW_DATA_ROOT or RAW_DATA_ROOT in resolved.parents:
        raise SilverRunError(
            "Silver output must not be written under data/raw/pubmed."
        )
    return resolved


def _rows_for_date(
    run_id: str,
    record: PubMedArticleRecord,
    source_batch_id: str,
) -> list[tuple[Any, ...]]:
    dates: tuple[PubMedDate | None, ...] = (
        record.publication_dates or (None,)
    )
    rows = []
    for date_index, raw_date in enumerate(dates):
        normalized = parse_pubmed_date(raw_date)
        rows.append(
            (
                run_id,
                record.pmid,
                date_index,
                source_batch_id,
                normalized.date_source,
                normalized.raw_text,
                normalized.raw_year,
                normalized.raw_month,
                normalized.raw_day,
                normalized.raw_season,
                normalized.raw_medline_date,
                normalized.year,
                normalized.month,
                normalized.day,
                normalized.precision,
                normalized.publication_date,
                normalized.year_in_range,
            )
        )
    return rows


def _mesh_rows(
    run_id: str,
    record: PubMedArticleRecord,
) -> list[tuple[Any, ...]]:
    by_ui: dict[str, dict[str, Any]] = {}
    for heading in record.mesh_headings:
        ui = heading.descriptor_ui
        name = normalize_text(heading.descriptor_name)
        if not ui or not name:
            continue
        entry = by_ui.setdefault(
            ui,
            {
                "name": name,
                "major_topic": heading.descriptor_major_topic,
                "qualifiers": set(),
            },
        )
        for qualifier in heading.qualifiers:
            entry["qualifiers"].add(
                (
                    qualifier.ui,
                    normalize_text(qualifier.name),
                    qualifier.major_topic,
                )
            )
    return [
        (
            run_id,
            record.pmid,
            record.source_batch_id,
            ui,
            values["name"],
            values["major_topic"],
            json.dumps(
                [
                    {"ui": ui_value, "name": name, "major_topic": major}
                    for ui_value, name, major in sorted(
                        values["qualifiers"],
                        key=lambda item: tuple(value or "" for value in item),
                    )
                ],
                ensure_ascii=False,
                sort_keys=True,
            ),
        )
        for ui, values in sorted(by_ui.items())
    ]


def _issue_row(payload: Mapping[str, Any]) -> tuple[Any, ...]:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    issue_id = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return (
        issue_id,
        payload["run_id"],
        payload.get("pmid"),
        payload.get("source_batch_id"),
        payload.get("record_index"),
        payload["issue_code"],
        payload["category"],
        payload["message"],
    )


INSERT_CHUNK_SIZE = 250
TABLE_COLUMN_TYPES: dict[str, dict[str, str]] = {
    "silver_run_summary": {
        "run_id": "VARCHAR",
        "configuration_fingerprint": "VARCHAR",
        "source_manifest_sha256": "VARCHAR",
        "article_count": "BIGINT",
        "valid_article_count": "BIGINT",
        "flagged_article_count": "BIGINT",
        "article_topic_count": "BIGINT",
        "orphan_topic_link_count": "BIGINT",
        "abstract_status_counts_json": "VARCHAR",
        "date_precision_counts_json": "VARCHAR",
        "topic_counts_json": "VARCHAR",
        "quality_rule_counts_json": "VARCHAR",
        "sample_id": "VARCHAR",
        "sample_checksum": "VARCHAR",
    },
    "articles": {
        "run_id": "VARCHAR",
        "pmid": "VARCHAR",
        "source_run_id": "VARCHAR",
        "source_batch_id": "VARCHAR",
        "title_raw": "VARCHAR",
        "title": "VARCHAR",
        "abstract_raw": "VARCHAR",
        "abstract_text": "VARCHAR",
        "abstract_status": "VARCHAR",
        "journal_title_raw": "VARCHAR",
        "journal_title": "VARCHAR",
        "book_title_raw": "VARCHAR",
        "book_title": "VARCHAR",
        "doi_raw": "VARCHAR",
        "doi": "VARCHAR",
        "primary_date_source": "VARCHAR",
        "primary_date_raw_text": "VARCHAR",
        "publication_year": "INTEGER",
        "publication_month": "INTEGER",
        "publication_day": "INTEGER",
        "date_precision": "VARCHAR",
        "publication_date": "DATE",
        "year_in_range": "BOOLEAN",
        "text_use_eligible": "BOOLEAN",
    },
    "article_dates": {
        "run_id": "VARCHAR",
        "pmid": "VARCHAR",
        "date_index": "INTEGER",
        "source_batch_id": "VARCHAR",
        "date_source": "VARCHAR",
        "raw_text": "VARCHAR",
        "raw_year": "VARCHAR",
        "raw_month": "VARCHAR",
        "raw_day": "VARCHAR",
        "raw_season": "VARCHAR",
        "raw_medline_date": "VARCHAR",
        "publication_year": "INTEGER",
        "publication_month": "INTEGER",
        "publication_day": "INTEGER",
        "date_precision": "VARCHAR",
        "publication_date": "DATE",
        "year_in_range": "BOOLEAN",
    },
    "article_authors": {
        "run_id": "VARCHAR",
        "pmid": "VARCHAR",
        "author_index": "INTEGER",
        "source_batch_id": "VARCHAR",
        "last_name": "VARCHAR",
        "fore_name": "VARCHAR",
        "initials": "VARCHAR",
        "suffix": "VARCHAR",
        "collective_name": "VARCHAR",
        "identifiers_json": "VARCHAR",
    },
    "article_abstract_sections": {
        "run_id": "VARCHAR",
        "pmid": "VARCHAR",
        "section_index": "INTEGER",
        "source_batch_id": "VARCHAR",
        "label": "VARCHAR",
        "category": "VARCHAR",
        "text": "VARCHAR",
    },
    "article_publication_types": {
        "run_id": "VARCHAR",
        "pmid": "VARCHAR",
        "publication_type_index": "INTEGER",
        "source_batch_id": "VARCHAR",
        "ui": "VARCHAR",
        "name": "VARCHAR",
        "major_topic": "VARCHAR",
    },
    "article_topics": {
        "run_id": "VARCHAR",
        "pmid": "VARCHAR",
        "topic_key": "VARCHAR",
    },
    "article_mesh_terms": {
        "run_id": "VARCHAR",
        "pmid": "VARCHAR",
        "source_batch_id": "VARCHAR",
        "descriptor_ui": "VARCHAR",
        "descriptor_name": "VARCHAR",
        "major_topic": "VARCHAR",
        "qualifiers_json": "VARCHAR",
    },
    "quality_results": {
        "run_id": "VARCHAR",
        "pmid": "VARCHAR",
        "source_batch_id": "VARCHAR",
        "overall_status": "VARCHAR",
        "failed_rule_count": "INTEGER",
        "failed_rules_json": "VARCHAR",
        "text_use_eligible": "BOOLEAN",
    },
    "quality_rule_results": {
        "run_id": "VARCHAR",
        "pmid": "VARCHAR",
        "source_batch_id": "VARCHAR",
        "rule_name": "VARCHAR",
        "passed": "BOOLEAN",
        "observed": "VARCHAR",
        "expected": "VARCHAR",
        "category": "VARCHAR",
    },
    "quality_issues": {
        "issue_id": "VARCHAR",
        "run_id": "VARCHAR",
        "pmid": "VARCHAR",
        "source_batch_id": "VARCHAR",
        "record_index": "INTEGER",
        "issue_code": "VARCHAR",
        "category": "VARCHAR",
        "message": "VARCHAR",
    },
    "embedding_sample_pmids": {
        "run_id": "VARCHAR",
        "sample_id": "VARCHAR",
        "pmid": "VARCHAR",
        "sample_rank": "INTEGER",
    },
}


def _insert_many(
    connection: duckdb.DuckDBPyConnection,
    table: str,
    columns: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    chunk_size: int = INSERT_CHUNK_SIZE,
) -> None:
    """Bulk-insert rows via DuckDB read_json over temp JSONL (no executemany)."""
    if not rows:
        return
    if chunk_size < 1:
        raise ValueError("chunk_size must be positive.")
    type_map = TABLE_COLUMN_TYPES.get(table)
    if type_map is None:
        raise ValueError(f"Unknown Silver table: {table!r}")
    col_sql = ", ".join(columns)
    col_spec = "{" + ", ".join(
        f"'{col}': '{type_map[col]}'" for col in columns
    ) + "}"
    for start in range(0, len(rows), chunk_size):
        chunk = rows[start : start + chunk_size]
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                suffix=".jsonl",
                delete=False,
            ) as handle:
                temp_path = Path(handle.name)
                for row in chunk:
                    handle.write(
                        json.dumps(
                            dict(zip(columns, row)),
                            ensure_ascii=False,
                        )
                    )
                    handle.write("\n")
            connection.execute(
                f"INSERT INTO {table} ({col_sql}) "
                f"SELECT {col_sql} FROM read_json("
                f"?, format='newline_delimited', columns={col_spec})",
                [str(temp_path)],
            )
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)


def _delete_run_rows(
    connection: duckdb.DuckDBPyConnection,
    run_id: str,
) -> None:
    for table in TABLES:
        connection.execute(f"DELETE FROM {table} WHERE run_id = ?", [run_id])


def _count_rows(
    connection: duckdb.DuckDBPyConnection,
    query: str,
    params: Sequence[Any] = (),
) -> int:
    return int(connection.execute(query, list(params)).fetchone()[0])


def _make_summary(
    connection: duckdb.DuckDBPyConnection,
    run_id: str,
    expected_topic_counts: Mapping[str, int],
    expected_without_dates: int | None,
    sample: SampleSelection,
    seed: str,
    sample_size: int,
) -> dict[str, Any]:
    article_count = _count_rows(
        connection, "SELECT COUNT(*) FROM articles WHERE run_id = ?", [run_id]
    )
    distinct_pmids = _count_rows(
        connection,
        "SELECT COUNT(DISTINCT pmid) FROM articles WHERE run_id = ?",
        [run_id],
    )
    article_topics_count = _count_rows(
        connection,
        "SELECT COUNT(*) FROM article_topics WHERE run_id = ?",
        [run_id],
    )
    multi_topic_pmids = _count_rows(
        connection,
        """SELECT COUNT(*) FROM (
            SELECT pmid FROM article_topics WHERE run_id = ?
            GROUP BY pmid HAVING COUNT(DISTINCT topic_key) >= 2
        )""",
        [run_id],
    )
    abstract_counts = dict(
        connection.execute(
            """SELECT abstract_status, COUNT(*) FROM articles
            WHERE run_id = ? GROUP BY abstract_status ORDER BY abstract_status""",
            [run_id],
        ).fetchall()
    )
    abstract_counts = {str(key): int(value) for key, value in abstract_counts.items()}
    date_counts = dict(
        connection.execute(
            """SELECT date_precision, COUNT(*) FROM articles
            WHERE run_id = ? GROUP BY date_precision ORDER BY date_precision""",
            [run_id],
        ).fetchall()
    )
    date_counts = {str(key): int(value) for key, value in date_counts.items()}
    missing_dates = date_counts.get("missing", 0)
    per_topic_counts = {
        str(topic): int(count)
        for topic, count in connection.execute(
            """SELECT topic_key, COUNT(DISTINCT pmid) FROM article_topics
            WHERE run_id = ? GROUP BY topic_key ORDER BY topic_key""",
            [run_id],
        ).fetchall()
    }
    abstract_bearing_topic_counts = {
        str(topic): int(count)
        for topic, count in connection.execute(
            """SELECT t.topic_key, COUNT(DISTINCT t.pmid)
            FROM article_topics t
            JOIN articles a ON a.run_id = t.run_id AND a.pmid = t.pmid
            WHERE t.run_id = ? AND a.text_use_eligible
            GROUP BY t.topic_key ORDER BY t.topic_key""",
            [run_id],
        ).fetchall()
    }
    per_rule_counts = {
        str(rule): {
            "passed": int(passed),
            "failed": int(failed),
        }
        for rule, passed, failed in connection.execute(
            """SELECT rule_name,
                SUM(CASE WHEN passed THEN 1 ELSE 0 END),
                SUM(CASE WHEN passed THEN 0 ELSE 1 END)
            FROM quality_rule_results WHERE run_id = ?
            GROUP BY rule_name ORDER BY rule_name""",
            [run_id],
        ).fetchall()
    }
    issue_categories = {
        str(category): int(count)
        for category, count in connection.execute(
            """SELECT category, COUNT(*) FROM quality_issues
            WHERE run_id = ? GROUP BY category ORDER BY category""",
            [run_id],
        ).fetchall()
    }
    valid_count = _count_rows(
        connection,
        "SELECT COUNT(*) FROM quality_results WHERE run_id = ? AND overall_status = 'valid'",
        [run_id],
    )
    flagged_count = _count_rows(
        connection,
        "SELECT COUNT(*) FROM quality_results WHERE run_id = ? AND overall_status = 'flagged'",
        [run_id],
    )
    mesh_rows = _count_rows(
        connection,
        "SELECT COUNT(*) FROM article_mesh_terms WHERE run_id = ?",
        [run_id],
    )
    distinct_mesh = _count_rows(
        connection,
        "SELECT COUNT(DISTINCT descriptor_ui) FROM article_mesh_terms WHERE run_id = ?",
        [run_id],
    )
    orphan_count = _count_rows(
        connection,
        "SELECT COUNT(*) FROM quality_issues WHERE run_id = ? AND issue_code = 'orphan_topic_link'",
        [run_id],
    )
    parse_errors = _count_rows(
        connection,
        "SELECT COUNT(*) FROM quality_issues WHERE run_id = ? AND category = 'parser'",
        [run_id],
    )
    sample_id = f"{run_id}-sample-{sample_size}-{seed}"
    sample_rows = _count_rows(
        connection,
        "SELECT COUNT(*) FROM embedding_sample_pmids WHERE run_id = ? AND sample_id = ?",
        [run_id, sample_id],
    )
    sample_ineligible = _count_rows(
        connection,
        """SELECT COUNT(*) FROM embedding_sample_pmids s
        JOIN articles a ON a.run_id = s.run_id AND a.pmid = s.pmid
        WHERE s.run_id = ? AND s.sample_id = ? AND NOT a.text_use_eligible""",
        [run_id, sample_id],
    )
    missing_mandatory = _count_rows(
        connection,
        """SELECT COUNT(DISTINCT t.pmid) FROM article_topics t
        JOIN articles a ON a.run_id = t.run_id AND a.pmid = t.pmid
        WHERE t.run_id = ? AND t.topic_key IN ('hbb', 'tp53')
          AND a.text_use_eligible
          AND NOT EXISTS (
              SELECT 1 FROM embedding_sample_pmids s
              WHERE s.run_id = t.run_id AND s.sample_id = ?
                AND s.pmid = t.pmid
          )""",
        [run_id, sample_id],
    )
    if sample_rows != sample_size or sample_ineligible or missing_mandatory:
        raise SilverRunError(
            "Sample verification failed: size, abstract eligibility, or "
            "mandatory HBB/TP53 inclusion does not reconcile."
        )
    if valid_count + flagged_count != article_count:
        raise SilverRunError(
            "Article quality totals do not reconcile: valid + flagged != total."
        )
    topic_comparison = {
        topic: {
            "actual": per_topic_counts.get(topic, 0),
            "manifest_retrieved_unique_pmids": expected,
            "matches": per_topic_counts.get(topic, 0) == expected,
        }
        for topic, expected in sorted(expected_topic_counts.items())
    }
    return {
        "run_id": run_id,
        "articles": article_count,
        "distinct_pmids": distinct_pmids,
        "parse_errors": parse_errors,
        "article_topics": article_topics_count,
        "pmids_with_2_or_more_topics": multi_topic_pmids,
        "orphan_topic_links": orphan_count,
        "per_topic_distinct_pmids": per_topic_counts,
        "per_topic_abstract_bearing_pmids": abstract_bearing_topic_counts,
        "per_topic_manifest_comparison": topic_comparison,
        "abstract_status_counts": abstract_counts,
        "abstract_not_present": article_count - abstract_counts.get("present", 0),
        "date_precision_counts": date_counts,
        "records_without_publication_dates": missing_dates,
        "manifest_records_without_publication_dates": expected_without_dates,
        "publication_date_missing_matches_manifest": (
            None if expected_without_dates is None else missing_dates == expected_without_dates
        ),
        "distinct_mesh_descriptors": distinct_mesh,
        "article_mesh_term_rows": mesh_rows,
        "quality": {
            "valid": valid_count,
            "flagged": flagged_count,
            "total": article_count,
            "reconciles": valid_count + flagged_count == article_count,
            "per_rule": per_rule_counts,
            "issues_by_category": issue_categories,
        },
        "sample": {
            "size": len(sample.pmids),
            "target_size": sample_size,
            "unique_pmids": len(set(sample.pmids)),
            "checksum": sample.checksum,
            "stratum_counts": dict(sample.stratum_counts),
            "topic_membership_counts": dict(sample.topic_membership_counts),
            "all_with_nonempty_abstract": sample_ineligible == 0,
            "seed": seed,
            "sample_id": sample_id,
        },
        "expected_hbb_abstract_bearing": EXPECTED_ABSTRACT_TOPICS["hbb"],
        "actual_hbb_abstract_bearing": abstract_bearing_topic_counts.get("hbb", 0),
        "expected_tp53_abstract_bearing": EXPECTED_ABSTRACT_TOPICS["tp53"],
        "actual_tp53_abstract_bearing": abstract_bearing_topic_counts.get("tp53", 0),
    }


def run_silver(
    run_dir: Path,
    *,
    output_dir: Path | None = None,
    sample_seed: str = DEFAULT_SAMPLE_SEED,
    sample_size: int = 8000,
    expected_abstract_topic_counts: Mapping[str, int] | None = None,
    limit_batches: int | None = None,
) -> dict[str, Any]:
    """Validate then transform a run, reading and releasing one XML batch at a time."""
    started = time.perf_counter()
    stage_times: dict[str, float] = {}
    connection: duckdb.DuckDBPyConnection | None = None
    try:
        run_dir = Path(run_dir).resolve()
        if limit_batches is not None and limit_batches < 1:
            raise SilverRunError("limit_batches must be positive.")
        stage_start = time.perf_counter()
        inventory: BronzeInventory = build_inventory(run_dir)
        stage_times["inventory"] = time.perf_counter() - stage_start
        if not inventory.batches:
            raise SilverRunError("Bronze run has no validated batches.")
        total_batches = len(inventory.batches)
        stage_start = time.perf_counter()
        if limit_batches is not None:
            validation = validate_bronze_run(
                run_dir,
                inventory,
                limit_batches=limit_batches,
            )
            print(
                f"partial validation ({len(validation.batches)} of {total_batches} batches)",
                flush=True,
            )
        else:
            validation = validate_bronze_run(run_dir, inventory)
        stage_times["bronze_validation"] = time.perf_counter() - stage_start
        quarantined = sum(batch.status != "valid" for batch in validation.batches)
        if validation.status != "passed" or quarantined:
            raise SilverRunError(
                f"Bronze run {inventory.run.run_id} is not eligible: "
                f"{quarantined} quarantined batch(es), "
                f"{len(validation.run_issues)} run-level issue(s)."
            )

        stage_start = time.perf_counter()
        manifest, expected_topic_counts = _source_metadata(run_dir)
        topic_map_path = run_dir / inventory.run.pmid_topics_file
        topics_by_pmid = _read_topics(topic_map_path)
        stage_times["manifest_topic_map"] = time.perf_counter() - stage_start
        expected_without_dates = manifest.get("counts", {}).get(
            "records_without_publication_dates"
        )
        if not isinstance(expected_without_dates, int):
            expected_without_dates = None
        destination = Path(output_dir) if output_dir else (
            DEFAULT_SILVER_ROOT / inventory.run.run_id
        )
        destination = _validate_output_location(run_dir, destination)
        destination.mkdir(parents=True, exist_ok=True)
        database_path = destination / "silver.duckdb"
        connection = duckdb.connect(str(database_path))
        _create_schema(connection)
        connection.execute("BEGIN TRANSACTION")
        try:
            run_id = inventory.run.run_id
            _delete_run_rows(connection, run_id)
            seen_pmids: set[str] = set()
            eligible_pmids: set[str] = set()
            processing_stages = {
                "read_xml": 0.0,
                "xml_parsing": 0.0,
                "normalization": 0.0,
                "quality_rules": 0.0,
                "duckdb_writes": 0.0,
            }
            selected_batches = tuple(validation.batches)
            batch_done = 0
            record_done = 0
            loop_started = time.perf_counter()
            last_progress_time = loop_started
            last_progress_batches = 0
            for validated_batch in selected_batches:
                if validated_batch.status != "valid":
                    raise SilverRunError(
                        f"Batch {validated_batch.batch_id} was not marked valid by Bronze."
                    )
                batch_path = _safe_batch_path(
                    run_dir,
                    validated_batch.relative_path,
                )
                batch_id = validated_batch.batch_id
                try:
                    batch_stage_start = time.perf_counter()
                    raw_xml = batch_path.read_bytes()
                    processing_stages["read_xml"] += (
                        time.perf_counter() - batch_stage_start
                    )
                    batch_stage_start = time.perf_counter()
                    parsed = parse_efetch_xml_with_issues(
                        raw_xml,
                        source_run_id=run_id,
                        source_batch_id=batch_id,
                    )
                    processing_stages["xml_parsing"] += (
                        time.perf_counter() - batch_stage_start
                    )
                except (OSError, PubMedParseError) as error:
                    raise SilverRunError(
                        f"Bronze-valid batch {batch_id} could not be parsed "
                        f"({type(error).__name__})."
                    ) from error

                article_rows: list[tuple[Any, ...]] = []
                date_rows: list[tuple[Any, ...]] = []
                author_rows: list[tuple[Any, ...]] = []
                section_rows: list[tuple[Any, ...]] = []
                publication_type_rows: list[tuple[Any, ...]] = []
                mesh_rows: list[tuple[Any, ...]] = []
                quality_rows: list[tuple[Any, ...]] = []
                quality_rule_rows: list[tuple[Any, ...]] = []
                issue_rows: list[tuple[Any, ...]] = []

                for parse_issue in parsed.issues:
                    issue_rows.append(
                        _issue_row(
                            issue_payload(
                                run_id=run_id,
                                pmid=None,
                                source_batch_id=batch_id,
                                code=parse_issue.code,
                                category="parser",
                                message=parse_issue.message,
                                record_index=parse_issue.record_index,
                            )
                        )
                    )
                for record in parsed.records:
                    if record.pmid in seen_pmids:
                        issue_rows.append(
                            _issue_row(
                                issue_payload(
                                    run_id=run_id,
                                    pmid=record.pmid,
                                    source_batch_id=batch_id,
                                    code="duplicate_pmid",
                                    category="parser",
                                    message=(
                                        "Duplicate PMID across source batches; "
                                        "the first valid record in source order was retained."
                                    ),
                                )
                            )
                        )
                        continue
                    seen_pmids.add(record.pmid)
                    topic_keys = sorted(topics_by_pmid.get(record.pmid, set()))
                    normalization_start = time.perf_counter()
                    primary_date = choose_primary_date(record.publication_dates)
                    abstract_text = normalize_text(record.abstract_text)
                    text_eligible = is_text_use_eligible(record)
                    normalized_doi = normalize_doi(record.doi)
                    normalization_count_done = True
                    article_rows.append(
                        (
                            run_id,
                            record.pmid,
                            record.source_run_id,
                            record.source_batch_id,
                            record.title,
                            normalize_text(record.title),
                            record.abstract_text,
                            abstract_text,
                            record.abstract_status,
                            record.journal_title,
                            normalize_text(record.journal_title),
                            record.book_title,
                            normalize_text(record.book_title),
                            record.doi,
                            normalized_doi,
                            primary_date.date_source,
                            primary_date.raw_text,
                            primary_date.year,
                            primary_date.month,
                            primary_date.day,
                            primary_date.precision,
                            primary_date.publication_date,
                            primary_date.year_in_range,
                            text_eligible,
                        )
                    )
                    date_rows.extend(
                        _rows_for_date(run_id, record, record.source_batch_id)
                    )
                    for author_index, author in enumerate(record.authors):
                        author_rows.append(
                            (
                                run_id,
                                record.pmid,
                                author_index,
                                record.source_batch_id,
                                author.last_name,
                                author.fore_name,
                                author.initials,
                                author.suffix,
                                author.collective_name,
                                json.dumps(
                                    [
                                        {
                                            "source": item.source,
                                            "identifier": item.identifier,
                                        }
                                        for item in author.identifiers
                                    ],
                                    ensure_ascii=False,
                                    sort_keys=True,
                                ),
                            )
                        )
                    for section_index, section in enumerate(record.abstract_sections):
                        section_rows.append(
                            (
                                run_id,
                                record.pmid,
                                section_index,
                                record.source_batch_id,
                                section.label,
                                section.category,
                                normalize_text(section.text) or "",
                            )
                        )
                    for type_index, publication_type in enumerate(
                        record.publication_types
                    ):
                        publication_type_rows.append(
                            (
                                run_id,
                                record.pmid,
                                type_index,
                                record.source_batch_id,
                                publication_type.ui,
                                normalize_text(publication_type.name),
                                publication_type.major_topic,
                            )
                        )
                    mesh_rows.extend(_mesh_rows(run_id, record))
                    if text_eligible:
                        eligible_pmids.add(record.pmid)

                    quality_start = time.perf_counter()
                    rules = evaluate_quality_rules(
                        record,
                        primary_date,
                        len(topic_keys),
                    )
                    processing_stages["quality_rules"] += (
                        time.perf_counter() - quality_start
                    )
                    processing_stages["normalization"] += (
                        quality_start - normalization_start
                    )
                    failed = [rule.rule_name for rule in rules if not rule.passed]
                    quality_rows.append(
                        (
                            run_id,
                            record.pmid,
                            record.source_batch_id,
                            "flagged" if failed else "valid",
                            len(failed),
                            json.dumps(failed, ensure_ascii=False),
                            text_eligible,
                        )
                    )
                    quality_rule_rows.extend(
                        (
                            run_id,
                            record.pmid,
                            record.source_batch_id,
                            rule.rule_name,
                            rule.passed,
                            rule.observed,
                            rule.expected,
                            rule.category,
                        )
                        for rule in rules
                    )
                    issue_rows.extend(
                        _issue_row(
                            issue_payload(
                                run_id=run_id,
                                pmid=record.pmid,
                                source_batch_id=record.source_batch_id,
                                code=rule.rule_name,
                                category=rule.category,
                                message=(
                                    f"Observed {rule.observed!r}; expected "
                                    f"{rule.expected}."
                                ),
                            )
                        )
                        for rule in rules
                        if not rule.passed
                    )

                writes_start = time.perf_counter()
                _insert_many(connection, "articles", (
                    "run_id", "pmid", "source_run_id", "source_batch_id",
                    "title_raw", "title", "abstract_raw", "abstract_text",
                    "abstract_status", "journal_title_raw", "journal_title",
                    "book_title_raw", "book_title", "doi_raw", "doi",
                    "primary_date_source", "primary_date_raw_text",
                    "publication_year", "publication_month", "publication_day",
                    "date_precision", "publication_date", "year_in_range",
                    "text_use_eligible",
                ), article_rows)
                _insert_many(connection, "article_dates", (
                    "run_id", "pmid", "date_index", "source_batch_id",
                    "date_source", "raw_text", "raw_year", "raw_month",
                    "raw_day", "raw_season", "raw_medline_date",
                    "publication_year", "publication_month", "publication_day",
                    "date_precision", "publication_date", "year_in_range",
                ), date_rows)
                _insert_many(connection, "article_authors", (
                    "run_id", "pmid", "author_index", "source_batch_id",
                    "last_name", "fore_name", "initials", "suffix",
                    "collective_name", "identifiers_json",
                ), author_rows)
                _insert_many(connection, "article_abstract_sections", (
                    "run_id", "pmid", "section_index", "source_batch_id",
                    "label", "category", "text",
                ), section_rows)
                _insert_many(connection, "article_publication_types", (
                    "run_id", "pmid", "publication_type_index", "source_batch_id",
                    "ui", "name", "major_topic",
                ), publication_type_rows)
                _insert_many(connection, "article_mesh_terms", (
                    "run_id", "pmid", "source_batch_id", "descriptor_ui",
                    "descriptor_name", "major_topic", "qualifiers_json",
                ), mesh_rows)
                _insert_many(connection, "quality_results", (
                    "run_id", "pmid", "source_batch_id", "overall_status",
                    "failed_rule_count", "failed_rules_json", "text_use_eligible",
                ), quality_rows)
                _insert_many(connection, "quality_rule_results", (
                    "run_id", "pmid", "source_batch_id", "rule_name", "passed",
                    "observed", "expected", "category",
                ), quality_rule_rows)
                _insert_many(connection, "quality_issues", (
                    "issue_id", "run_id", "pmid", "source_batch_id",
                    "record_index", "issue_code", "category", "message",
                ), issue_rows)
                processing_stages["duckdb_writes"] += (
                    time.perf_counter() - writes_start
                )
                batch_done += 1
                record_done += len(parsed.records)
                del raw_xml, parsed
                if batch_done % 10 == 0 or batch_done == len(selected_batches):
                    now = time.perf_counter()
                    window = batch_done - last_progress_batches
                    print(
                        json.dumps({
                            "progress": True,
                            "elapsed_seconds": round(now - started, 3),
                            "batches_done": batch_done,
                            "batches_total": len(selected_batches),
                            "records_done": record_done,
                            "peak_process_working_set_bytes": (
                                _peak_process_working_set_bytes()
                            ),
                            "seconds_per_batch_window": round(
                                (now - last_progress_time) / window, 3
                            ),
                            "seconds_per_batch_average": round(
                                (now - loop_started) / batch_done, 3
                            ),
                        }),
                        flush=True,
                    )
                    last_progress_time = now
                    last_progress_batches = batch_done

            topic_rows, orphan_links = topic_link_rows(
                run_id,
                topics_by_pmid,
                seen_pmids,
            )
            _insert_many(
                connection,
                "article_topics",
                ("run_id", "pmid", "topic_key"),
                topic_rows,
            )
            orphan_issue_rows: list[tuple[Any, ...]] = []
            for pmid, topic in orphan_links:
                payload = issue_payload(
                    run_id=run_id,
                    pmid=pmid,
                    source_batch_id="",
                    code="orphan_topic_link",
                    category="topic_link",
                    message=f"Topic {topic} has no corresponding Silver article.",
                )
                payload["source_batch_id"] = None
                orphan_issue_rows.append(_issue_row(payload))
            _insert_many(
                connection,
                "quality_issues",
                (
                    "issue_id", "run_id", "pmid", "source_batch_id",
                    "record_index", "issue_code", "category", "message",
                ),
                orphan_issue_rows,
            )

            if limit_batches is not None:
                connection.execute("COMMIT")
                article_count = _count_rows(
                    connection,
                    "SELECT COUNT(*) FROM articles WHERE run_id = ?",
                    [run_id],
                )
                topic_count = _count_rows(
                    connection,
                    "SELECT COUNT(*) FROM article_topics WHERE run_id = ?",
                    [run_id],
                )
                stage_times.update(processing_stages)
                stage_times["elapsed"] = time.perf_counter() - started
                return {
                    "pilot": True,
                    "run_id": run_id,
                    "limit_batches": batch_done,
                    "records_parsed": record_done,
                    "articles": article_count,
                    "article_topics": topic_count,
                    "elapsed_seconds": round(time.perf_counter() - started, 3),
                    "peak_process_working_set_bytes": (
                        _peak_process_working_set_bytes()
                    ),
                    "stage_seconds": {
                        key: round(value, 6)
                        for key, value in stage_times.items()
                    },
                    "database_path": str(database_path),
                }

            all_topics = sorted(
                {topic for keys in topics_by_pmid.values() for topic in keys}
                | set(EXPECTED_ABSTRACT_TOPICS)
            )
            topic_eligible_counts = {
                topic: sum(
                    pmid in eligible_pmids and topic in topics_by_pmid.get(pmid, set())
                    for pmid in topics_by_pmid
                )
                for topic in all_topics
            }
            if expected_abstract_topic_counts is not None:
                mismatches = {
                    topic: {
                        "expected": expected,
                        "actual": topic_eligible_counts.get(topic, 0),
                    }
                    for topic, expected in sorted(
                        expected_abstract_topic_counts.items()
                    )
                    if topic_eligible_counts.get(topic, 0) != expected
                }
                if mismatches:
                    # Diagnostics are printed before the exception triggers ROLLBACK.
                    print(
                        json.dumps(
                            {
                                "snapshot_count_mismatch": mismatches,
                                "per_topic_abstract_bearing_pmids": topic_eligible_counts,
                                "eligible_pmids_total": len(eligible_pmids),
                                "articles_parsed": len(seen_pmids),
                                "action": "rolling back; sample not built",
                            },
                            sort_keys=True,
                        ),
                        file=sys.stderr,
                        flush=True,
                    )
                    topic, values = next(iter(mismatches.items()))
                    raise SilverSnapshotMismatch(
                        topic, values["expected"], values["actual"]
                    )

            sample = select_embedding_sample(
                eligible_pmids,
                topics_by_pmid,
                seed=sample_seed,
                sample_size=sample_size,
            )
            sample_id = f"{run_id}-sample-{sample_size}-{sample_seed}"
            _insert_many(
                connection,
                "embedding_sample_pmids",
                ("run_id", "sample_id", "pmid", "sample_rank"),
                [
                    (run_id, sample_id, pmid, rank)
                    for rank, pmid in enumerate(sample.pmids, start=1)
                ],
            )
            summary = _make_summary(
                connection,
                run_id,
                expected_topic_counts,
                expected_without_dates,
                sample,
                sample_seed,
                sample_size,
            )
            summary["configuration_fingerprint"] = inventory.run.configuration_fingerprint
            summary["source_manifest_sha256"] = inventory.run.source_manifest_sha256
            _insert_many(
                connection,
                "silver_run_summary",
                (
                    "run_id", "configuration_fingerprint",
                    "source_manifest_sha256", "article_count",
                    "valid_article_count", "flagged_article_count",
                    "article_topic_count", "orphan_topic_link_count",
                    "abstract_status_counts_json", "date_precision_counts_json",
                    "topic_counts_json", "quality_rule_counts_json",
                    "sample_id", "sample_checksum",
                ),
                [
                    (
                        run_id,
                        inventory.run.configuration_fingerprint,
                        inventory.run.source_manifest_sha256,
                        summary["articles"],
                        summary["quality"]["valid"],
                        summary["quality"]["flagged"],
                        summary["article_topics"],
                        summary["orphan_topic_links"],
                        json.dumps(summary["abstract_status_counts"], sort_keys=True),
                        json.dumps(summary["date_precision_counts"], sort_keys=True),
                        json.dumps(summary["per_topic_distinct_pmids"], sort_keys=True),
                        json.dumps(summary["quality"]["per_rule"], sort_keys=True),
                        sample_id,
                        sample.checksum,
                    )
                ],
            )
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise

        manifest_payload = sample_manifest(
            sample,
            run_id=inventory.run.run_id,
            seed=sample_seed,
            sample_size=sample_size,
        )
        sample_manifest_path = destination / "sample_manifest.json"
        write_sample_manifest(sample_manifest_path, manifest_payload)
        summary["database_path"] = str(database_path)
        summary["sample_manifest_path"] = str(sample_manifest_path)
        summary["silver_tables"] = list(TABLES)
        summary["validation"] = {
            "status": validation.status,
            "valid_batches": sum(batch.status == "valid" for batch in validation.batches),
            "quarantined_batches": quarantined,
        }
        summary["topic_map_pmids"] = len(topics_by_pmid)
        summary["manifest_unique_pmids"] = manifest.get("counts", {}).get("unique_pmids")
        summary["manifest_records_with_abstracts"] = manifest.get("counts", {}).get(
            "records_with_abstracts"
        )
        summary["elapsed_seconds"] = round(time.perf_counter() - started, 3)
        summary["peak_process_working_set_bytes"] = (
            _peak_process_working_set_bytes()
        )
        stage_times["elapsed"] = time.perf_counter() - started
        summary["stage_seconds"] = {
            key: round(value, 6)
            for key, value in stage_times.items()
        }
        return summary
    finally:
        if connection is not None:
            connection.close()


def table_digests(database_path: Path) -> dict[str, str]:
    """Hash every Silver table deterministically without materializing it all."""
    connection = duckdb.connect(str(database_path), read_only=True)
    try:
        digests = {}
        for table in TABLES:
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


def query_summary(database_path: Path, run_id: str) -> dict[str, Any]:
    connection = duckdb.connect(str(database_path), read_only=True)
    try:
        summary = connection.execute(
            "SELECT * FROM silver_run_summary WHERE run_id = ?", [run_id]
        ).fetchone()
        if summary is None:
            raise SilverRunError(f"No Silver summary exists for run {run_id}.")
        return {
            "run_id": summary[0],
            "article_count": summary[3],
            "valid_article_count": summary[4],
            "flagged_article_count": summary[5],
            "article_topic_count": summary[6],
            "orphan_topic_link_count": summary[7],
            "sample_id": summary[12],
            "sample_checksum": summary[13],
        }
    finally:
        connection.close()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate and transform a local PubMed Bronze run into Silver."
    )
    parser.add_argument("run_dir", type=Path, help="Local Bronze acquisition run.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Output directory (default: data/silver/pubmed/<run_id>).",
    )
    parser.add_argument("--sample-seed", default=DEFAULT_SAMPLE_SEED)
    parser.add_argument("--sample-size", type=int, default=8000)
    parser.add_argument(
        "--limit-batches",
        type=int,
        help="Process only the first N validated batches; skip sample publication.",
    )
    parser.add_argument(
        "--skip-snapshot-count-check",
        action="store_true",
        help="Do not enforce the known HBB/TP53 abstract-bearing counts.",
    )
    args = parser.parse_args(argv)
    expected = None if args.skip_snapshot_count_check else EXPECTED_ABSTRACT_TOPICS
    try:
        result = run_silver(
            args.run_dir,
            output_dir=args.output_dir,
            sample_seed=args.sample_seed,
            sample_size=args.sample_size,
            expected_abstract_topic_counts=expected,
            limit_batches=args.limit_batches,
        )
    except (SilverRunError, OSError, duckdb.Error) as error:
        print(f"Silver run failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
