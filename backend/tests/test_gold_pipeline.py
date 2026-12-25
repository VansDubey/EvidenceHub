from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import duckdb

from data_engineering.gold.pg_loader import (
    LOADED_PG_TABLES,
    PGLoadError,
    load_gold_to_postgres,
)
from data_engineering.gold.pipeline import (
    GOLD_TABLES,
    GoldRunError,
    gold_table_digests,
    run_gold,
)
from data_engineering.silver.pipeline import _create_schema as create_silver_schema


def _build_silver_fixture(silver_db: Path, *, run_id: str = "gold-test-run") -> None:
    """Create a small, self-contained Silver DuckDB fixture covering edge cases."""
    con = duckdb.connect(str(silver_db))
    try:
        create_silver_schema(con)
        # 4 articles:
        #   101: brca1 + tp53, year 2023, present abstract, in sample, valid
        #   102: brca1, year NULL (invalid date), missing abstract, NOT in sample, flagged
        #   103: hbb, year 2027 (ahead-of-print), present abstract, in sample, flagged
        #   104: egfr, year 2023, present abstract, NOT in sample, valid
        con.executemany(
            """
            INSERT INTO articles (
                run_id, pmid, source_run_id, source_batch_id,
                title_raw, title, abstract_raw, abstract_text, abstract_status,
                journal_title_raw, journal_title, book_title_raw, book_title,
                doi_raw, doi, primary_date_source, primary_date_raw_text,
                publication_year, publication_month, publication_day,
                date_precision, publication_date, year_in_range, text_use_eligible
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    run_id, "101", run_id, "b1",
                    "Title 101", "Title 101", "Abstract 101", "Abstract 101", "present",
                    "Nature", "Nature", None, None,
                    "10.1000/101", "10.1000/101", "pubdate", "2023-05-01",
                    2023, 5, 1, "day", "2023-05-01", True, True,
                ),
                (
                    run_id, "102", run_id, "b1",
                    "Title 102", "Title 102", None, None, "missing",
                    "Science", "Science", None, None,
                    None, None, "pubdate", "1996 Sep-Oct",
                    None, None, None, "invalid", None, None, False,
                ),
                (
                    run_id, "103", run_id, "b1",
                    "Title 103", "Title 103", "Abstract 103", "Abstract 103", "present",
                    "Blood", "Blood", None, None,
                    "10.1000/103", "10.1000/103", "pubdate", "2027",
                    2027, None, None, "year", None, False, True,
                ),
                (
                    run_id, "104", run_id, "b1",
                    "Title 104", "Title 104", "Abstract 104", "Abstract 104", "present",
                    "Cell", "Cell", None, None,
                    None, None, "pubdate", "2023-06",
                    2023, 6, None, "month", None, True, True,
                ),
            ],
        )
        con.executemany(
            "INSERT INTO article_topics (run_id, pmid, topic_key) VALUES (?, ?, ?)",
            [
                (run_id, "101", "brca1"),
                (run_id, "101", "tp53"),
                (run_id, "102", "brca1"),
                (run_id, "103", "hbb"),
                (run_id, "104", "egfr"),
            ],
        )
        con.executemany(
            """
            INSERT INTO article_publication_types (
                run_id, pmid, publication_type_index, source_batch_id, ui, name, major_topic
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (run_id, "101", 0, "b1", "D016428", "Journal Article", "N"),
                (run_id, "101", 1, "b1", "D016454", "Review", "N"),
                (run_id, "103", 0, "b1", "D016428", "Journal Article", "N"),
            ],
        )
        con.executemany(
            """
            INSERT INTO article_mesh_terms (
                run_id, pmid, source_batch_id, descriptor_ui, descriptor_name,
                major_topic, qualifiers_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (run_id, "101", "b1", "D001943", "Breast Neoplasms", "Y", "[]"),
                (run_id, "101", "b1", "D006801", "Humans", "N", "[]"),
                (run_id, "102", "b1", "D001943", "Breast Neoplasms", "N", "[]"),
                (run_id, "103", "b1", "D000755", "Anemia, Sickle Cell", "Y", "[]"),
            ],
        )
        con.executemany(
            """
            INSERT INTO embedding_sample_pmids (run_id, sample_id, pmid, sample_rank)
            VALUES (?, ?, ?, ?)
            """,
            [
                (run_id, f"{run_id}-sample-2-test", "101", 1),
                (run_id, f"{run_id}-sample-2-test", "103", 2),
            ],
        )
        con.executemany(
            """
            INSERT INTO quality_results (
                run_id, pmid, source_batch_id, overall_status,
                failed_rule_count, failed_rules_json, text_use_eligible
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (run_id, "101", "b1", "valid", 0, "[]", True),
                (run_id, "102", "b1", "flagged", 2, '["abstract_text_eligible","publication_date_parseable"]', False),
                (run_id, "103", "b1", "flagged", 1, '["publication_year_in_range"]', True),
                (run_id, "104", "b1", "valid", 0, "[]", True),
            ],
        )
        rules_by_pmid = {
            "101": {
                "title_present": True,
                "abstract_status_consistent": True,
                "abstract_text_eligible": True,
                "publication_date_parseable": True,
                "publication_year_in_range": True,
                "mesh_descriptors_identified": True,
                "topic_associated": True,
            },
            "102": {
                "title_present": True,
                "abstract_status_consistent": True,
                "abstract_text_eligible": False,
                "publication_date_parseable": False,
                "publication_year_in_range": True,
                "mesh_descriptors_identified": True,
                "topic_associated": True,
            },
            "103": {
                "title_present": True,
                "abstract_status_consistent": True,
                "abstract_text_eligible": True,
                "publication_date_parseable": True,
                "publication_year_in_range": False,
                "mesh_descriptors_identified": True,
                "topic_associated": True,
            },
            "104": {
                "title_present": True,
                "abstract_status_consistent": True,
                "abstract_text_eligible": True,
                "publication_date_parseable": True,
                "publication_year_in_range": True,
                "mesh_descriptors_identified": True,
                "topic_associated": True,
            },
        }
        qrule_rows = [
            (run_id, pmid, "b1", rule, passed, "ok" if passed else "fail", "expected", "cat")
            for pmid, rules in rules_by_pmid.items()
            for rule, passed in rules.items()
        ]
        con.executemany(
            """
            INSERT INTO quality_rule_results (
                run_id, pmid, source_batch_id, rule_name, passed, observed, expected, category
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            qrule_rows,
        )
        con.execute(
            """
            INSERT INTO silver_run_summary VALUES (
                ?, 'fp', 'sha', 4, 2, 2, 5, 0, '{}', '{}', '{}', '{}', 'sid', 'scsum'
            )
            """,
            [run_id],
        )
    finally:
        con.close()


class _FakeCopy:
    def __init__(self, target_list: list[tuple]):
        self._target = target_list

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def write_row(self, row):
        self._target.append(tuple(row))


class _FakeCursor:
    def __init__(self, state: dict):
        self._state = state
        self.rowcount = 0
        self._last_count = 0

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql: str, params=None):
        self._state["sql"].append((sql.strip(), params))
        normalized = " ".join(sql.split())
        if normalized.startswith("DELETE FROM articles WHERE pmid LIKE 'TEST-%'"):
            self.rowcount = self._state.pop("synthetic_articles_left", 0)
        elif normalized.startswith("DELETE FROM mesh_terms WHERE descriptor_ui LIKE 'TEST-MESH-%'"):
            self.rowcount = self._state.pop("synthetic_mesh_left", 0)
        elif normalized.startswith("DELETE FROM dossier_citations"):
            self.rowcount = 0
        elif normalized.startswith("SELECT COUNT(*) FROM "):
            table = normalized.split("SELECT COUNT(*) FROM ", 1)[1].split()[0]
            if "in_embedding_sample" in normalized:
                self._last_count = sum(
                    1 for row in self._state["copied"].get("_stage_articles", []) if row[8]
                )
            elif table == "topics":
                self._last_count = 5
            else:
                stage_name = f"_stage_{table}"
                self._last_count = len(self._state["copied"].get(stage_name, []))
        else:
            self.rowcount = 0

    def copy(self, sql: str):
        self._state["copy_sql"].append(sql.strip())
        table = sql.split("COPY ", 1)[1].split()[0]
        bucket = self._state["copied"].setdefault(table, [])
        bucket.clear()
        return _FakeCopy(bucket)

    def fetchone(self):
        return (self._last_count,)


class _FakeRawConnection:
    def __init__(self, state: dict):
        self._state = state

    def cursor(self):
        return _FakeCursor(self._state)

    def commit(self):
        self._state["commits"] += 1

    def rollback(self):
        self._state["rollbacks"] += 1

    def close(self):
        self._state["closed"] += 1


class _FakeEngine:
    def __init__(self, state: dict, dialect_name: str = "postgresql"):
        self._state = state
        self.dialect = SimpleNamespace(name=dialect_name)

    def raw_connection(self):
        return _FakeRawConnection(self._state)


class GoldPipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.silver_dir = self.root / "silver"
        self.silver_dir.mkdir()
        self.silver_db = self.silver_dir / "silver.duckdb"
        self.gold_dir = self.root / "gold"
        _build_silver_fixture(self.silver_db)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_gold_aggregations_null_and_future_years_sample_flag_and_dq(self):
        silver_sha_before = hashlib.sha256(self.silver_db.read_bytes()).hexdigest()
        result = run_gold(self.silver_db, output_dir=self.gold_dir)
        silver_sha_after = hashlib.sha256(self.silver_db.read_bytes()).hexdigest()
        self.assertEqual(silver_sha_before, silver_sha_after)

        self.assertEqual(result["article_search_view_distinct_pmids"], 4)
        self.assertEqual(result["article_search_view_in_embedding_sample"], 2)
        self.assertEqual(result["table_row_counts"]["article_search_view"], 4)
        self.assertEqual(result["table_row_counts"]["data_quality_results"], 7)

        con = duckdb.connect(str(self.gold_dir / "gold.duckdb"), read_only=True)
        try:
            # topic_year_trends: verify NULL year (brca1) and 2027 year (hbb) preserved
            trends = {
                (t, y): (a, ab, s)
                for t, y, a, ab, s in con.execute(
                    """SELECT topic_slug, publication_year, article_count,
                              abstract_present_count, sampled_article_count
                       FROM topic_year_trends"""
                ).fetchall()
            }
            self.assertEqual(trends[("brca1", 2023)], (1, 1, 1))
            self.assertEqual(trends[("brca1", None)], (1, 0, 0))
            self.assertEqual(trends[("tp53", 2023)], (1, 1, 1))
            self.assertEqual(trends[("hbb", 2027)], (1, 1, 1))
            self.assertEqual(trends[("egfr", 2023)], (1, 1, 0))
            self.assertEqual(sum(v[0] for v in trends.values()), 5)

            # article_search_view: sample flag, primary_topic, JSON arrays, quality_status
            asv = {
                row[0]: row[1:]
                for row in con.execute(
                    """SELECT pmid, primary_topic, topic_slugs, publication_types,
                              mesh_terms, in_embedding_sample, quality_status
                       FROM article_search_view"""
                ).fetchall()
            }
            self.assertEqual(asv["101"][0], "brca1")
            self.assertEqual(json.loads(asv["101"][1]), ["brca1", "tp53"])
            self.assertEqual(json.loads(asv["101"][2]), ["Journal Article", "Review"])
            self.assertEqual(json.loads(asv["101"][3]), ["Breast Neoplasms", "Humans"])
            self.assertIs(asv["101"][4], True)
            self.assertEqual(asv["101"][5], "valid")

            self.assertIs(asv["102"][4], False)
            self.assertEqual(asv["102"][5], "flagged")
            self.assertIs(asv["103"][4], True)
            self.assertEqual(asv["103"][5], "flagged")
            self.assertIs(asv["104"][4], False)

            # mesh_term_frequency: Breast Neoplasms appears in 2 brca1 articles & 1 tp53 article
            mtf = {
                (t, d): c
                for t, d, c in con.execute(
                    "SELECT topic_slug, descriptor_name, article_count FROM mesh_term_frequency"
                ).fetchall()
            }
            self.assertEqual(mtf[("brca1", "Breast Neoplasms")], 2)
            self.assertEqual(mtf[("tp53", "Breast Neoplasms")], 1)
            self.assertEqual(mtf[("hbb", "Anemia, Sickle Cell")], 1)

            # data_quality_results: 7 rules, each reconciles to 4
            dq = {
                r: (p, f, tot, st)
                for r, p, f, tot, st in con.execute(
                    """SELECT rule_name, passed_count, failed_count, total_count, status
                       FROM data_quality_results"""
                ).fetchall()
            }
            self.assertEqual(len(dq), 7)
            for rule, (p, f, tot, st) in dq.items():
                self.assertEqual(p + f, tot)
                self.assertEqual(tot, 4)
            self.assertEqual(dq["abstract_text_eligible"], (3, 1, 4, "warning"))
            self.assertEqual(dq["publication_year_in_range"], (3, 1, 4, "warning"))
            self.assertEqual(dq["title_present"], (4, 0, 4, "passed"))
        finally:
            con.close()

    def test_gold_rerun_is_idempotent(self):
        first = run_gold(self.silver_db, output_dir=self.gold_dir)
        gold_db = Path(first["database_path"])
        before = gold_table_digests(gold_db)
        second = run_gold(self.silver_db, output_dir=self.gold_dir)
        after = gold_table_digests(gold_db)
        self.assertEqual(set(before), set(GOLD_TABLES))
        self.assertEqual(before, after)
        self.assertEqual(first["table_row_counts"], second["table_row_counts"])

    def test_gold_refuses_output_inside_silver_directory(self):
        with self.assertRaisesRegex(GoldRunError, "cannot target raw or Silver"):
            run_gold(self.silver_db, output_dir=self.silver_dir / "nested")

    def test_pg_loader_copy_on_conflict_cleanup_and_idempotent_rerun(self):
        gold_res = run_gold(self.silver_db, output_dir=self.gold_dir)
        gold_db = Path(gold_res["database_path"])

        state = {
            "sql": [],
            "copy_sql": [],
            "copied": {},
            "commits": 0,
            "rollbacks": 0,
            "closed": 0,
            "synthetic_articles_left": 6,
            "synthetic_mesh_left": 3,
        }
        engine = _FakeEngine(state)

        run1 = load_gold_to_postgres(
            self.silver_db,
            gold_db,
            engine=engine,
            cleanup_synthetic=True,
            batch_size=2,
        )
        run2 = load_gold_to_postgres(
            self.silver_db,
            gold_db,
            engine=engine,
            cleanup_synthetic=True,
            batch_size=2,
        )

        self.assertEqual(state["commits"], 2)
        self.assertEqual(state["rollbacks"], 0)
        self.assertEqual(run1["removed_synthetic"], {"dossier_citations": 0, "articles": 6, "mesh_terms": 3})
        self.assertEqual(run2["removed_synthetic"], {"dossier_citations": 0, "articles": 0, "mesh_terms": 0})
        self.assertEqual(run1["pg_table_counts"], run2["pg_table_counts"])
        self.assertEqual(run1["pg_articles_in_embedding_sample"], 2)
        self.assertEqual(set(run1["pg_table_counts"]), set(LOADED_PG_TABLES))

        all_sql = "\n".join(stmt for stmt, _ in state["sql"])
        self.assertIn("ON CONFLICT (pmid) DO UPDATE", all_sql)
        self.assertIn("ON CONFLICT (descriptor_ui) DO UPDATE", all_sql)
        self.assertIn("ON CONFLICT (article_id, topic_id) DO NOTHING", all_sql)
        self.assertIn("ON CONFLICT (topic_slug, publication_year) DO UPDATE", all_sql)
        self.assertIn("ON CONFLICT (topic_slug, descriptor_name) DO UPDATE", all_sql)
        self.assertIn("ON CONFLICT (run_id, rule_name) DO UPDATE", all_sql)
        self.assertIn("DELETE FROM dossier_citations", all_sql)
        self.assertIn("DELETE FROM articles WHERE pmid LIKE 'TEST-%'", all_sql)
        self.assertTrue(any("COPY _stage_articles" in c for c in state["copy_sql"]))

    def test_pg_loader_rejects_non_postgres_engine(self):
        gold_res = run_gold(self.silver_db, output_dir=self.gold_dir)
        gold_db = Path(gold_res["database_path"])
        engine = _FakeEngine({}, dialect_name="sqlite")
        with self.assertRaisesRegex(PGLoadError, "PostgreSQL engine"):
            load_gold_to_postgres(self.silver_db, gold_db, engine=engine)


if __name__ == "__main__":
    unittest.main()
