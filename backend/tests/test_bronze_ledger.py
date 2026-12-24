import importlib.util
import tempfile
import unittest
from pathlib import Path

from data_engineering.bronze.ledger import (
    LedgerError,
    build_ledger_plan,
    load_ledger_config,
    write_local_duckdb_ledger,
)


class BronzeLedgerTests(unittest.TestCase):
    def setUp(self):
        self.run_id = "run-1"
        self.volume_run_path = (
            "/Volumes/workspace/bronze/pubmed_raw/runs/run-1"
        )
        self.run_record = {
            "run_id": self.run_id,
            "configuration_fingerprint": "fingerprint",
            "pmid_topics_file": "pmid_topics.jsonl",
            "pmid_topics_sha256": "map-sha",
            "unique_pmids": 3,
            "records_with_abstracts": 2,
            "source_manifest_sha256": "manifest-sha",
            "status": "completed",
        }
        self.batches = [
            {
                "run_id": self.run_id,
                "batch_id": "efetch_000001",
                "relative_path": "batches/efetch_000001.xml",
                "sha256": "batch-sha-1",
                "bytes": 10,
                "requested_pmid_count": 2,
                "returned_pmid_count": 2,
                "missing_pmid_count": 0,
                "status": "completed",
                "resolved": True,
            },
            {
                "run_id": self.run_id,
                "batch_id": "efetch_000002",
                "relative_path": "batches/efetch_000002.xml",
                "sha256": "batch-sha-2",
                "bytes": 20,
                "requested_pmid_count": 1,
                "returned_pmid_count": 1,
                "missing_pmid_count": 0,
                "status": "completed",
                "resolved": True,
            },
        ]
        self.volume_files = {
            f"{self.volume_run_path}/manifest.json": 30,
            f"{self.volume_run_path}/pmid_topics.jsonl": 40,
            f"{self.volume_run_path}/acquisition_summary.md": 50,
            f"{self.volume_run_path}/batches/efetch_000001.xml": 10,
            f"{self.volume_run_path}/batches/efetch_000002.xml": 20,
        }
        self.receipt = {
            "run_id": self.run_id,
            "files": [
                self._receipt_file("manifest.json", "manifest-sha", 30),
                self._receipt_file("pmid_topics.jsonl", "map-sha", 40),
                self._receipt_file("acquisition_summary.md", "summary-sha", 50),
                self._receipt_file(
                    "batches/efetch_000001.xml",
                    "batch-sha-1",
                    10,
                ),
                self._receipt_file(
                    "batches/efetch_000002.xml",
                    "batch-sha-2",
                    20,
                ),
            ],
        }

    def _receipt_file(self, relative_path, sha256, byte_count, verified=True):
        return {
            "relative_path": relative_path,
            "sha256": sha256,
            "bytes": byte_count,
            "sha256_verified": verified,
        }

    def _plan(self, **overrides):
        arguments = {
            "run_record": self.run_record,
            "batch_records": self.batches,
            "volume_file_sizes": self.volume_files,
            "upload_receipt": self.receipt,
            "volume_run_path": self.volume_run_path,
            "landed_at": "2026-12-22T07:00:00Z",
        }
        arguments.update(overrides)
        return build_ledger_plan(**arguments)

    def test_builds_batch_rows_only_with_matching_volume_size_and_verified_hash(self):
        plan = self._plan()

        self.assertEqual(plan.registered_count, 2)
        self.assertEqual(plan.missing_count, 0)
        self.assertEqual(plan.mismatched_count, 0)
        self.assertEqual(plan.unverified_count, 0)
        self.assertEqual(plan.run_row.batch_count, 2)
        self.assertEqual(plan.run_row.unique_pmids, 3)

    def test_table_and_receipt_names_are_loaded_from_shared_config(self):
        config_path = (
            Path(__file__).resolve().parents[1]
            / "data_engineering"
            / "bronze"
            / "databricks_upload_config.json"
        )

        config = load_ledger_config(config_path)

        self.assertEqual(config.run_inventory_table, "bronze_run_inventory")
        self.assertEqual(config.batch_inventory_table, "bronze_batch_inventory")
        self.assertEqual(
            config.registration_receipts_directory,
            "registration_receipts",
        )

    def test_missing_volume_file_is_not_registered(self):
        remote_files = dict(self.volume_files)
        remote_files.pop(
            f"{self.volume_run_path}/batches/efetch_000001.xml"
        )

        plan = self._plan(volume_file_sizes=remote_files)

        self.assertEqual(plan.registered_count, 1)
        self.assertEqual(plan.missing_count, 1)
        self.assertIsNone(plan.run_row)
        self.assertNotIn(
            "efetch_000001",
            {row.batch_id for row in plan.batch_rows},
        )

    def test_volume_size_mismatch_is_not_registered(self):
        remote_files = dict(self.volume_files)
        remote_files[
            f"{self.volume_run_path}/batches/efetch_000001.xml"
        ] = 11

        plan = self._plan(volume_file_sizes=remote_files)

        self.assertEqual(plan.mismatched_count, 1)
        self.assertNotIn(
            "efetch_000001",
            {row.batch_id for row in plan.batch_rows},
        )
        self.assertIsNone(plan.run_row)

    def test_batch_without_local_sha_verification_is_not_registered(self):
        receipt = dict(self.receipt)
        receipt["files"] = [
            (
                self._receipt_file(
                    "batches/efetch_000001.xml",
                    "batch-sha-1",
                    10,
                    verified=False,
                )
                if item["relative_path"] == "batches/efetch_000001.xml"
                else item
            )
            for item in self.receipt["files"]
        ]

        plan = self._plan(upload_receipt=receipt)

        self.assertEqual(plan.unverified_count, 1)
        self.assertNotIn(
            "efetch_000001",
            {row.batch_id for row in plan.batch_rows},
        )
        self.assertIsNone(plan.run_row)

    def test_unverified_run_sidecar_prevents_run_registration(self):
        receipt = dict(self.receipt)
        receipt["files"] = [
            (
                self._receipt_file(
                    "pmid_topics.jsonl",
                    "map-sha",
                    40,
                    verified=False,
                )
                if item["relative_path"] == "pmid_topics.jsonl"
                else item
            )
            for item in self.receipt["files"]
        ]

        plan = self._plan(upload_receipt=receipt)

        self.assertEqual(plan.registered_count, 2)
        self.assertIsNone(plan.run_row)
        self.assertTrue(any("pmid_topics.jsonl" in issue for issue in plan.issues))

    def test_duplicate_input_rows_do_not_multiply_batch_rows(self):
        plan = self._plan(batch_records=self.batches + [self.batches[0]])

        self.assertEqual(plan.duplicate_input_count, 1)
        self.assertEqual(len(plan.batch_rows), 2)
        self.assertEqual(plan.run_row.batch_count, len(plan.batch_rows))

    def test_rerunning_pure_plan_keeps_registered_row_counts_unchanged(self):
        first = self._plan()
        second = self._plan()

        self.assertEqual(first.batch_rows, second.batch_rows)
        self.assertEqual(first.run_row, second.run_row)
        self.assertEqual(
            (len(first.batch_rows), int(first.run_row is not None)),
            (len(second.batch_rows), int(second.run_row is not None)),
        )

    def test_run_totals_must_match_batch_returned_counts(self):
        inconsistent_run = dict(self.run_record, unique_pmids=4)

        plan = self._plan(run_record=inconsistent_run)

        self.assertIsNone(plan.run_row)
        self.assertTrue(
            any("sum of batch returned_pmid_count" in issue for issue in plan.issues)
        )

    @unittest.skipUnless(
        importlib.util.find_spec("duckdb"),
        "DuckDB is not installed; request approval before adding the dependency.",
    )
    def test_local_duckdb_ledger_rerun_keeps_row_counts_unchanged(self):
        plan = self._plan()
        with tempfile.TemporaryDirectory() as temporary_directory:
            database_path = Path(temporary_directory) / "bronze_ledger.duckdb"
            first = write_local_duckdb_ledger(plan, database_path)
            second = write_local_duckdb_ledger(plan, database_path)

        self.assertEqual((first.run_rows, first.batch_rows), (1, 2))
        self.assertEqual((second.run_rows, second.batch_rows), (1, 2))

    @unittest.skipUnless(
        importlib.util.find_spec("duckdb"),
        "DuckDB is not installed; request approval before adding the dependency.",
    )
    def test_local_duckdb_writer_refuses_incomplete_plan(self):
        remote_files = dict(self.volume_files)
        remote_files.pop(
            f"{self.volume_run_path}/batches/efetch_000001.xml"
        )
        plan = self._plan(volume_file_sizes=remote_files)
        with tempfile.TemporaryDirectory() as temporary_directory:
            database_path = Path(temporary_directory) / "incomplete.duckdb"

            with self.assertRaises(LedgerError):
                write_local_duckdb_ledger(plan, database_path)

            self.assertFalse(database_path.exists())


if __name__ == "__main__":
    unittest.main()
