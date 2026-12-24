import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from data_engineering.bronze.inventory import (
    BronzeInventoryError,
    assert_existing_run_is_identical,
    build_inventory,
    verify_inventory,
)


class BronzeInventoryTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.run_dir = self.root / "sample-run"
        self.run_dir.mkdir()
        (self.run_dir / "batches").mkdir()

        self.xml_bytes = b"<PubmedArticleSet><sample>raw bytes</sample></PubmedArticleSet>"
        (self.run_dir / "batches" / "efetch_000001.xml").write_bytes(self.xml_bytes)
        topic_map = (
            '{"pmid":"101","topic_keys":["hbb"]}\n'
            '{"pmid":"202","topic_keys":["tp53"]}\n'
        ).encode("utf-8")
        (self.run_dir / "pmid_topics.jsonl").write_bytes(topic_map)
        (self.run_dir / "acquisition_summary.md").write_text(
            "# Sample run\n", encoding="utf-8"
        )

        self.manifest = {
            "run_id": "sample-run",
            "configuration_fingerprint": "fingerprint-123",
            "status": "completed",
            "pmid_topics_file": "pmid_topics.jsonl",
            "pmid_topics_sha256": hashlib.sha256(topic_map).hexdigest(),
            "counts": {
                "records_fetched": 2,
                "records_with_abstracts": 1,
                "records_without_abstracts": 1,
                "unique_pmids": 2,
            },
            "batches": [
                {
                    "batch_id": "efetch_000001",
                    "file": "batches/efetch_000001.xml",
                    "sha256": hashlib.sha256(self.xml_bytes).hexdigest(),
                    "bytes": len(self.xml_bytes),
                    "record_count": 2,
                    "requested_pmids": ["101", "202"],
                    "returned_pmids": ["101", "202"],
                    "missing_pmids": [],
                    "status": "completed",
                    "resolved": True,
                }
            ],
        }
        self._write_manifest()

    def tearDown(self):
        self.temporary_directory.cleanup()

    def _write_manifest(self):
        (self.run_dir / "manifest.json").write_text(
            json.dumps(self.manifest, sort_keys=True),
            encoding="utf-8",
        )

    def test_build_and_verify_inventory_uses_manifest_counts_and_streamed_hashes(self):
        inventory = build_inventory(self.run_dir)

        self.assertEqual(inventory.run.run_id, "sample-run")
        self.assertEqual(inventory.run.unique_pmids, 2)
        self.assertEqual(inventory.run.records_with_abstracts, 1)
        self.assertEqual(inventory.batches[0].requested_pmid_count, 2)
        self.assertEqual(inventory.batches[0].returned_pmid_count, 2)
        self.assertEqual(inventory.batches[0].missing_pmid_count, 0)
        self.assertEqual(inventory.batches[0].sha256, self.manifest["batches"][0]["sha256"])

        result = verify_inventory(self.run_dir, inventory)

        self.assertTrue(result.passed)
        self.assertEqual(result.batches_inventoried, 1)
        self.assertEqual(result.pmids_covered, 2)
        self.assertEqual(result.total_bytes, len(self.xml_bytes))

    def test_verification_reports_changed_batch_checksum_and_size(self):
        inventory = build_inventory(self.run_dir)
        batch_path = self.run_dir / "batches" / "efetch_000001.xml"
        batch_path.write_bytes(self.xml_bytes + b" altered")

        result = verify_inventory(self.run_dir, inventory)

        self.assertFalse(result.passed)
        self.assertEqual(result.checksum_mismatches, ("batches/efetch_000001.xml",))
        self.assertEqual(result.byte_mismatches, ("batches/efetch_000001.xml",))

    def test_verification_reports_missing_batch_file(self):
        inventory = build_inventory(self.run_dir)
        (self.run_dir / "batches" / "efetch_000001.xml").unlink()

        result = verify_inventory(self.run_dir, inventory)

        self.assertFalse(result.passed)
        self.assertEqual(result.missing_files, ("batches/efetch_000001.xml",))

    def test_build_rejects_manifest_paths_outside_run_directory(self):
        self.manifest["batches"][0]["file"] = "../outside.xml"
        self._write_manifest()

        with self.assertRaises(BronzeInventoryError):
            build_inventory(self.run_dir)

    def test_map_rows_must_match_manifest_unique_count(self):
        inventory = build_inventory(self.run_dir)
        (self.run_dir / "pmid_topics.jsonl").write_text(
            '{"pmid":"101","topic_keys":["hbb"]}\n',
            encoding="utf-8",
        )

        result = verify_inventory(self.run_dir, inventory)

        self.assertFalse(result.passed)
        self.assertIn(
            "pmid_topics.jsonl",
            result.checksum_mismatches,
        )
        self.assertIn(
            "PMID-topic map row count differs from run counts.",
            result.consistency_errors,
        )

    def test_map_pmid_set_must_match_returned_batch_pmid_set(self):
        inventory = build_inventory(self.run_dir)
        (self.run_dir / "pmid_topics.jsonl").write_text(
            '{"pmid":"101","topic_keys":["hbb"]}\n'
            '{"pmid":"303","topic_keys":["tp53"]}\n',
            encoding="utf-8",
        )

        result = verify_inventory(self.run_dir, inventory)

        self.assertFalse(result.passed)
        self.assertIn(
            "PMID-topic map does not match the batch returned PMID set.",
            result.consistency_errors,
        )

    def test_identical_existing_run_is_allowed_but_changed_run_is_refused(self):
        inventory = build_inventory(self.run_dir)
        destination = self.root / "destination"
        shutil.copytree(self.run_dir, destination)

        assert_existing_run_is_identical(destination, inventory)

        (destination / "batches" / "efetch_000001.xml").write_bytes(b"changed")
        with self.assertRaises(BronzeInventoryError):
            assert_existing_run_is_identical(destination, inventory)

    def test_existing_run_with_an_unexpected_file_is_refused(self):
        inventory = build_inventory(self.run_dir)
        destination = self.root / "destination"
        shutil.copytree(self.run_dir, destination)
        (destination / "extra.txt").write_text("unexpected", encoding="utf-8")

        with self.assertRaises(BronzeInventoryError):
            assert_existing_run_is_identical(destination, inventory)

    def test_unparseable_xml_bytes_are_not_parsed_by_inventory(self):
        raw_bytes = b"this is deliberately not XML"
        batch_path = self.run_dir / "batches" / "efetch_000001.xml"
        batch_path.write_bytes(raw_bytes)
        self.manifest["batches"][0]["sha256"] = hashlib.sha256(raw_bytes).hexdigest()
        self.manifest["batches"][0]["bytes"] = len(raw_bytes)
        self._write_manifest()

        result = verify_inventory(self.run_dir, build_inventory(self.run_dir))

        self.assertTrue(result.passed)


if __name__ == "__main__":
    unittest.main()
