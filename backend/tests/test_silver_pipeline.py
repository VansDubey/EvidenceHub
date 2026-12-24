import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import duckdb

from data_engineering.silver.pipeline import (
    INSERT_CHUNK_SIZE,
    TABLE_COLUMN_TYPES,
    TABLES,
    SilverRunError,
    SilverSnapshotMismatch,
    _create_schema,
    _insert_many,
    run_silver,
    table_digests,
)


def _article(pmid, title, abstract, *, dates=True, nested=False, mesh=False):
    title_xml = (
        "<ArticleTitle>Nested <i>evidence</i> title</ArticleTitle>"
        if nested
        else f"<ArticleTitle>{title}</ArticleTitle>"
    )
    abstract_xml = (
        ""
        if abstract is None
        else f"<Abstract><AbstractText Label=\"RESULTS\">{abstract}</AbstractText></Abstract>"
    )
    date_xml = (
        "<Journal><Title>Test Journal</Title><JournalIssue><PubDate>"
        "<Year>2024</Year><Month>Apr</Month></PubDate></JournalIssue></Journal>"
        "<ArticleDate><Year>2024</Year><Month>4</Month><Day>9</Day></ArticleDate>"
        if dates and pmid == "101"
        else (
            "<Journal><Title>Test Journal</Title><JournalIssue><PubDate>"
            "<Year>2022</Year></PubDate></JournalIssue></Journal>"
            if dates
            else ""
        )
    )
    mesh_xml = (
        """<MeshHeadingList>
          <MeshHeading><DescriptorName UI="D000001">Evidence Term</DescriptorName>
            <QualifierName UI="Q000001">genetics</QualifierName></MeshHeading>
          <MeshHeading><DescriptorName UI="D000001">Evidence Term</DescriptorName>
            <QualifierName UI="Q000002">analysis</QualifierName></MeshHeading>
        </MeshHeadingList>"""
        if mesh
        else ""
    )
    return (
        "<PubmedArticle><MedlineCitation>"
        f"<PMID>{pmid}</PMID><Article>{date_xml}{title_xml}{abstract_xml}"
        "<AuthorList><Author><LastName>Author</LastName><ForeName>Test</ForeName>"
        "<Identifier Source=\"ORCID\">0000-0000-0000-0001</Identifier></Author></AuthorList>"
        "<PublicationTypeList><PublicationType UI=\"D016428\">Journal Article"
        "</PublicationType></PublicationTypeList></Article>"
        f"{mesh_xml}</MedlineCitation>"
        "<PubmedData><ArticleIdList><ArticleId IdType=\"doi\">"
        "https://doi.org/10.1000/TEST.1</ArticleId></ArticleIdList></PubmedData>"
        "</PubmedArticle>"
    )


def make_run(run_dir):
    run_dir.mkdir(parents=True)
    batch_dir = run_dir / "batches"
    batch_dir.mkdir()
    topic_by_pmid = {
        "101": ["hbb", "brca1"],
        "102": ["tp53"],
        "103": ["brca1"],
        "104": ["brca1"],
        "105": ["cftr"],
        "106": ["cftr"],
        "107": ["egfr"],
        "108": ["egfr"],
        "109": ["brca1"],
        "110": ["cftr"],
    }
    articles = [
        _article("101", "", "Nested abstract.", nested=True, mesh=True),
        _article("102", "TP53 title", "Book-like abstract."),
        _article("103", "BRCA one", "BRCA abstract one."),
        _article("104", "BRCA two", "BRCA abstract two."),
        _article("105", "CFTR one", "CFTR abstract one."),
        _article("106", "CFTR two", "CFTR abstract two."),
        _article("107", "EGFR one", "EGFR abstract one."),
        _article("108", "EGFR two", "EGFR abstract two."),
        _article("109", "Empty abstract", "   "),
        _article("110", "No abstract", None, dates=False),
    ]
    xml_bytes = (
        "<PubmedArticleSet>" + "".join(articles) + "</PubmedArticleSet>"
    ).encode("utf-8")
    batch_path = batch_dir / "efetch_000001.xml"
    batch_path.write_bytes(xml_bytes)
    topic_map = "".join(
        json.dumps({"pmid": pmid, "topic_keys": keys}, sort_keys=True) + "\n"
        for pmid, keys in sorted(topic_by_pmid.items())
    ).encode("utf-8")
    (run_dir / "pmid_topics.jsonl").write_bytes(topic_map)
    (run_dir / "acquisition_summary.md").write_text(
        "# Local Silver fixture\n",
        encoding="utf-8",
    )
    topic_counts = {}
    for keys in topic_by_pmid.values():
        for topic in keys:
            topic_counts[topic] = topic_counts.get(topic, 0) + 1
    manifest = {
        "run_id": "silver-test-run",
        "configuration_fingerprint": "fingerprint-test",
        "status": "completed",
        "pmid_topics_file": "pmid_topics.jsonl",
        "pmid_topics_sha256": hashlib.sha256(topic_map).hexdigest(),
        "counts": {
            "records_fetched": len(articles),
            "records_with_abstracts": 8,
            "records_without_publication_dates": 1,
            "unique_pmids": len(articles),
        },
        "topics": {
            topic: {"retrieved_unique_pmids": count}
            for topic, count in sorted(topic_counts.items())
        },
        "batches": [
            {
                "batch_id": "efetch_000001",
                "file": "batches/efetch_000001.xml",
                "sha256": hashlib.sha256(xml_bytes).hexdigest(),
                "bytes": len(xml_bytes),
                "record_count": len(articles),
                "requested_pmids": sorted(topic_by_pmid),
                "returned_pmids": sorted(topic_by_pmid),
                "missing_pmids": [],
                "status": "completed",
                "resolved": True,
            }
        ],
    }
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest, sort_keys=True),
        encoding="utf-8",
    )


def source_hashes(directory):
    return {
        path.relative_to(directory).as_posix(): hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
        for path in directory.rglob("*")
        if path.is_file()
    }


class SilverPipelineTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.run_dir = self.root / "source-run"
        self.output_dir = self.root / "silver-output"
        make_run(self.run_dir)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_builds_relations_quality_and_deterministic_sample(self):
        result = run_silver(
            self.run_dir,
            output_dir=self.output_dir,
            sample_seed="fixture-seed",
            sample_size=8,
        )
        database_path = self.output_dir / "silver.duckdb"
        connection = duckdb.connect(str(database_path), read_only=True)
        try:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM articles").fetchone()[0],
                10,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(DISTINCT pmid) FROM articles"
                ).fetchone()[0],
                10,
            )
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM article_topics").fetchone()[0],
                10 + 1,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM article_mesh_terms"
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute(
                    """SELECT COUNT(*) FROM article_dates
                    WHERE pmid = '110' AND date_precision = 'missing'"""
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM embedding_sample_pmids"
                ).fetchone()[0],
                8,
            )
            self.assertEqual(
                connection.execute(
                    """SELECT COUNT(*) FROM quality_issues
                    WHERE issue_code = 'abstract_text_eligible'"""
                ).fetchone()[0],
                2,
            )
            qualifiers = json.loads(
                connection.execute(
                    """SELECT qualifiers_json FROM article_mesh_terms
                    WHERE descriptor_ui = 'D000001'"""
                ).fetchone()[0]
            )
            self.assertEqual(
                {(item["ui"], item["name"]) for item in qualifiers},
                {("Q000001", "genetics"), ("Q000002", "analysis")},
            )
            self.assertEqual(
                connection.execute(
                    "SELECT doi FROM articles WHERE pmid = '101'"
                ).fetchone()[0],
                "10.1000/test.1",
            )
            self.assertEqual(
                connection.execute(
                    "SELECT title FROM articles WHERE pmid = '101'"
                ).fetchone()[0],
                "Nested evidence title",
            )
            self.assertEqual(
                connection.execute(
                    """SELECT publication_date FROM articles WHERE pmid = '101'"""
                ).fetchone()[0].isoformat(),
                "2024-04-09",
            )
            self.assertEqual(
                connection.execute(
                    """SELECT COUNT(*) FROM article_abstract_sections
                    WHERE pmid = '101' AND label = 'RESULTS'"""
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute(
                    """SELECT COUNT(*) FROM article_authors
                    WHERE pmid = '101' AND identifiers_json LIKE '%0000-0000%'"""
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute(
                    """SELECT COUNT(*) FROM article_publication_types
                    WHERE pmid = '101' AND ui = 'D016428'"""
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute(
                    """SELECT COUNT(*) FROM embedding_sample_pmids s
                    JOIN article_topics t USING (run_id, pmid)"""
                ).fetchone()[0],
                9,
            )
            quality = connection.execute(
                """SELECT
                    SUM(CASE WHEN overall_status = 'valid' THEN 1 ELSE 0 END),
                    SUM(CASE WHEN overall_status = 'flagged' THEN 1 ELSE 0 END)
                FROM quality_results"""
            ).fetchone()
            self.assertEqual(sum(quality), 10)
        finally:
            connection.close()

        self.assertEqual(result["articles"], 10)
        self.assertEqual(result["article_topics"], 11)
        self.assertEqual(result["orphan_topic_links"], 0)
        self.assertEqual(result["abstract_status_counts"], {
            "empty": 1, "missing": 1, "present": 8
        })
        self.assertEqual(result["records_without_publication_dates"], 1)
        self.assertEqual(result["sample"]["size"], 8)
        self.assertEqual(result["quality"]["valid"] + result["quality"]["flagged"], 10)
        self.assertTrue(result["quality"]["reconciles"])

    def test_rerun_replaces_each_table_without_changing_content(self):
        first = run_silver(
            self.run_dir,
            output_dir=self.output_dir,
            sample_seed="fixture-seed",
            sample_size=8,
        )
        before = table_digests(Path(first["database_path"]))
        second = run_silver(
            self.run_dir,
            output_dir=self.output_dir,
            sample_seed="fixture-seed",
            sample_size=8,
        )
        after = table_digests(Path(second["database_path"]))
        self.assertEqual(before, after)
        self.assertEqual(first["sample"]["checksum"], second["sample"]["checksum"])

    def test_limit_batches_processes_only_requested_prefix_without_sample(self):
        result = run_silver(
            self.run_dir,
            output_dir=self.output_dir,
            limit_batches=1,
            expected_abstract_topic_counts=None,
        )
        self.assertTrue(result["pilot"])
        self.assertEqual(result["limit_batches"], 1)
        self.assertEqual(result["articles"], 10)
        self.assertIn("bronze_validation", result["stage_seconds"])
        self.assertIn("duckdb_writes", result["stage_seconds"])
        self.assertFalse((self.output_dir / "sample_manifest.json").exists())

    def test_refuses_unvalidated_bronze_without_modifying_source_files(self):
        batch_path = self.run_dir / "batches" / "efetch_000001.xml"
        batch_path.write_bytes(batch_path.read_bytes() + b" altered")
        before = source_hashes(self.run_dir)
        with self.assertRaisesRegex(SilverRunError, "not eligible"):
            run_silver(
                self.run_dir,
                output_dir=self.output_dir,
                sample_size=8,
                expected_abstract_topic_counts=None,
            )
        self.assertEqual(source_hashes(self.run_dir), before)
        self.assertFalse((self.output_dir / "silver.duckdb").exists())

    def test_records_bad_article_and_continues_after_it(self):
        batch_path = self.run_dir / "batches" / "efetch_000001.xml"
        xml = batch_path.read_text(encoding="utf-8")
        xml = xml.replace(
            "</PubmedArticleSet>",
            "<PubmedArticle><MedlineCitation><Article>"
            "<ArticleTitle>Bad record without PMID</ArticleTitle>"
            "</Article></MedlineCitation></PubmedArticle></PubmedArticleSet>",
        )
        batch_path.write_text(xml, encoding="utf-8")
        before = source_hashes(self.run_dir)
        validation = SimpleNamespace(
            status="passed",
            run_issues=(),
            batches=(
                SimpleNamespace(
                    status="valid",
                    batch_id="efetch_000001",
                    relative_path="batches/efetch_000001.xml",
                ),
            ),
        )

        with patch(
            "data_engineering.silver.pipeline.validate_bronze_run",
            return_value=validation,
        ):
            result = run_silver(
                self.run_dir,
                output_dir=self.output_dir,
                sample_seed="fixture-seed",
                sample_size=8,
                expected_abstract_topic_counts=None,
            )

        self.assertEqual(result["articles"], 10)
        self.assertEqual(result["parse_errors"], 1)
        self.assertEqual(source_hashes(self.run_dir), before)
        connection = duckdb.connect(
            str(self.output_dir / "silver.duckdb"),
            read_only=True,
        )
        try:
            self.assertEqual(
                connection.execute(
                    """SELECT COUNT(*) FROM quality_issues
                    WHERE issue_code = 'invalid_article_record'
                    AND category = 'parser'"""
                ).fetchone()[0],
                1,
            )
        finally:
            connection.close()

    def test_insert_many_chunk_boundaries(self):
        columns = ("run_id", "pmid", "topic_key")
        for count in (0, 1, INSERT_CHUNK_SIZE, INSERT_CHUNK_SIZE + 1):
            with self.subTest(count=count):
                connection = duckdb.connect(":memory:")
                try:
                    _create_schema(connection)
                    rows = [("r1", str(i), "brca1") for i in range(count)]
                    connection.execute("BEGIN TRANSACTION")
                    _insert_many(
                        connection,
                        "article_topics",
                        columns,
                        rows,
                        chunk_size=INSERT_CHUNK_SIZE,
                    )
                    connection.execute("COMMIT")
                    actual = connection.execute(
                        "SELECT COUNT(*) FROM article_topics"
                    ).fetchone()[0]
                    self.assertEqual(actual, count)
                finally:
                    connection.close()

    def test_insert_many_preserves_nulls_empty_strings_and_unicode(self):
        columns = (
            "run_id", "pmid", "source_run_id", "source_batch_id",
            "title_raw", "title", "abstract_raw", "abstract_text",
            "abstract_status", "journal_title_raw", "journal_title",
            "book_title_raw", "book_title", "doi_raw", "doi",
            "primary_date_source", "primary_date_raw_text",
            "publication_year", "publication_month", "publication_day",
            "date_precision", "publication_date", "year_in_range",
            "text_use_eligible",
        )
        unicode_title = "Étude α/β — 日本語 \"quote\" \\slash\nline2"
        row = (
            "r1", "999", "sr1", "b1",
            unicode_title, unicode_title, "", None,
            "empty", None, None,
            None, None, None, None,
            "pubdate", "2024-05-06",
            2024, 5, 6,
            "day", "2024-05-06", True,
            False,
        )
        connection = duckdb.connect(":memory:")
        try:
            _create_schema(connection)
            connection.execute("BEGIN TRANSACTION")
            _insert_many(connection, "articles", columns, [row])
            connection.execute("COMMIT")
            stored = connection.execute(
                """SELECT title, abstract_raw, abstract_text, journal_title,
                          publication_year, publication_date, year_in_range,
                          text_use_eligible
                   FROM articles WHERE pmid = '999'"""
            ).fetchone()
            self.assertEqual(stored[0], unicode_title)
            self.assertEqual(stored[1], "")
            self.assertIsNone(stored[2])
            self.assertIsNone(stored[3])
            self.assertEqual(stored[4], 2024)
            self.assertEqual(stored[5].isoformat(), "2024-05-06")
            self.assertIs(stored[6], True)
            self.assertIs(stored[7], False)
        finally:
            connection.close()

    def test_insert_many_rolls_back_entire_transaction_on_error(self):
        columns = ("run_id", "pmid", "topic_key")
        rows = [
            ("r1", "1", "brca1"),
            ("r1", "2", "cftr"),
            ("r1", "1", "brca1"),  # duplicate PK in second chunk
        ]
        connection = duckdb.connect(":memory:")
        try:
            _create_schema(connection)
            connection.execute("BEGIN TRANSACTION")
            with self.assertRaises(duckdb.ConstraintException):
                _insert_many(
                    connection,
                    "article_topics",
                    columns,
                    rows,
                    chunk_size=2,
                )
            connection.execute("ROLLBACK")
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM article_topics").fetchone()[0],
                0,
            )
        finally:
            connection.close()

    def test_insert_many_deletes_temp_files_on_success_and_failure(self):
        columns = ("run_id", "pmid", "topic_key")
        temp_root = self.root / "insert-temp"
        temp_root.mkdir()
        connection = duckdb.connect(":memory:")
        try:
            _create_schema(connection)
            with patch.object(tempfile, "tempdir", str(temp_root)):
                connection.execute("BEGIN TRANSACTION")
                _insert_many(
                    connection,
                    "article_topics",
                    columns,
                    [("r1", str(i), "brca1") for i in range(5)],
                    chunk_size=2,
                )
                connection.execute("COMMIT")
                self.assertEqual(list(temp_root.iterdir()), [])

                connection.execute("BEGIN TRANSACTION")
                with self.assertRaises(duckdb.ConstraintException):
                    _insert_many(
                        connection,
                        "article_topics",
                        columns,
                        [("r1", "0", "brca1")],  # duplicate primary key
                    )
                connection.execute("ROLLBACK")
                self.assertEqual(list(temp_root.iterdir()), [])
        finally:
            connection.close()

    def test_column_type_map_matches_create_table_definitions(self):
        connection = duckdb.connect(":memory:")
        try:
            _create_schema(connection)
            self.assertEqual(set(TABLE_COLUMN_TYPES), set(TABLES))
            for table in TABLES:
                with self.subTest(table=table):
                    described = [
                        (row[0], row[1])
                        for row in connection.execute(f"DESCRIBE {table}").fetchall()
                    ]
                    self.assertEqual(
                        described,
                        list(TABLE_COLUMN_TYPES[table].items()),
                    )
        finally:
            connection.close()

    def test_snapshot_mismatch_prints_counts_then_rolls_back(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            with self.assertRaises(SilverSnapshotMismatch):
                run_silver(
                    self.run_dir,
                    output_dir=self.output_dir,
                    sample_size=8,
                    expected_abstract_topic_counts={"tp53": 999},
                )
        diagnostics = json.loads(stderr.getvalue().strip().splitlines()[-1])
        self.assertEqual(diagnostics["snapshot_count_mismatch"]["tp53"]["expected"], 999)
        self.assertIn("per_topic_abstract_bearing_pmids", diagnostics)
        self.assertIn("brca1", diagnostics["per_topic_abstract_bearing_pmids"])
        connection = duckdb.connect(
            str(self.output_dir / "silver.duckdb"), read_only=True
        )
        try:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM articles").fetchone()[0], 0
            )
        finally:
            connection.close()
        self.assertFalse((self.output_dir / "sample_manifest.json").exists())

    def test_limit_batches_validates_only_selected_batches_and_prints_notice(self):
        two_batch_dir = self.root / "two-batch-run"
        batch_dir = two_batch_dir / "batches"
        batch_dir.mkdir(parents=True)
        b1_xml = (
            "<PubmedArticleSet>"
            + _article("201", "Batch one", "Abstract one.")
            + "</PubmedArticleSet>"
        ).encode("utf-8")
        b2_xml = (
            "<PubmedArticleSet>"
            + _article("202", "Batch two", "Abstract two.")
            + "</PubmedArticleSet>"
        ).encode("utf-8")
        (batch_dir / "efetch_000001.xml").write_bytes(b1_xml)
        # Deliberately corrupt batch 2 on disk to prove partial validation skips it.
        (batch_dir / "efetch_000002.xml").write_bytes(b2_xml + b" CORRUPT")
        topic_map = (
            json.dumps({"pmid": "201", "topic_keys": ["brca1"]}, sort_keys=True) + "\n"
            + json.dumps({"pmid": "202", "topic_keys": ["cftr"]}, sort_keys=True) + "\n"
        ).encode("utf-8")
        (two_batch_dir / "pmid_topics.jsonl").write_bytes(topic_map)
        (two_batch_dir / "acquisition_summary.md").write_text("# Fixture\n", encoding="utf-8")
        manifest = {
            "run_id": "two-batch-fixture",
            "configuration_fingerprint": "fp-2",
            "status": "completed",
            "pmid_topics_file": "pmid_topics.jsonl",
            "pmid_topics_sha256": hashlib.sha256(topic_map).hexdigest(),
            "counts": {
                "records_fetched": 2,
                "records_with_abstracts": 2,
                "records_without_publication_dates": 0,
                "unique_pmids": 2,
            },
            "topics": {
                "brca1": {"retrieved_unique_pmids": 1},
                "cftr": {"retrieved_unique_pmids": 1},
            },
            "batches": [
                {
                    "batch_id": "efetch_000001",
                    "file": "batches/efetch_000001.xml",
                    "sha256": hashlib.sha256(b1_xml).hexdigest(),
                    "bytes": len(b1_xml),
                    "record_count": 1,
                    "requested_pmids": ["201"],
                    "returned_pmids": ["201"],
                    "missing_pmids": [],
                    "status": "completed",
                    "resolved": True,
                },
                {
                    "batch_id": "efetch_000002",
                    "file": "batches/efetch_000002.xml",
                    "sha256": hashlib.sha256(b2_xml).hexdigest(),
                    "bytes": len(b2_xml),
                    "record_count": 1,
                    "requested_pmids": ["202"],
                    "returned_pmids": ["202"],
                    "missing_pmids": [],
                    "status": "completed",
                    "resolved": True,
                },
            ],
        }
        (two_batch_dir / "manifest.json").write_text(
            json.dumps(manifest, sort_keys=True),
            encoding="utf-8",
        )

        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            result = run_silver(
                two_batch_dir,
                output_dir=self.root / "pilot-out",
                limit_batches=1,
                expected_abstract_topic_counts=None,
            )
        self.assertIn("partial validation (1 of 2 batches)", stdout.getvalue())
        self.assertEqual(result["articles"], 1)

        with self.assertRaisesRegex(SilverRunError, "not eligible"):
            run_silver(
                two_batch_dir,
                output_dir=self.root / "full-out",
                sample_size=2,
                expected_abstract_topic_counts=None,
            )


if __name__ == "__main__":
    unittest.main()
