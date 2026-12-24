import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from data_engineering.bronze.inventory import build_inventory
from data_engineering.bronze.validation import (
    main,
    validate_bronze_run,
    write_validation_report,
)


class BronzeValidationTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.run_dir = self.root / "sample-run"
        (self.run_dir / "batches").mkdir(parents=True)
        self.batch_path = self.run_dir / "batches" / "efetch_000001.xml"
        self.xml_bytes = b"""<PubmedArticleSet>
          <PubmedArticle><MedlineCitation><PMID>101</PMID></MedlineCitation></PubmedArticle>
          <PubmedArticle><MedlineCitation><PMID>202</PMID></MedlineCitation></PubmedArticle>
        </PubmedArticleSet>"""
        self.batch_path.write_bytes(self.xml_bytes)
        topic_map = (
            '{"pmid":"101","topic_keys":["hbb"]}\n'
            '{"pmid":"202","topic_keys":["tp53"]}\n'
        ).encode("utf-8")
        (self.run_dir / "pmid_topics.jsonl").write_bytes(topic_map)
        (self.run_dir / "acquisition_summary.md").write_text(
            "# Sample run\n",
            encoding="utf-8",
        )
        self.manifest = {
            "run_id": "sample-run",
            "configuration_fingerprint": "fingerprint-123",
            "status": "completed",
            "pmid_topics_file": "pmid_topics.jsonl",
            "pmid_topics_sha256": hashlib.sha256(topic_map).hexdigest(),
            "counts": {
                "records_fetched": 2,
                "records_with_abstracts": 0,
                "records_without_abstracts": 2,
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

    def _source_hashes(self, directory=None):
        directory = directory or self.run_dir
        return {
            path.relative_to(directory).as_posix(): hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
            for path in directory.rglob("*")
            if path.is_file()
        }

    def _assert_source_hashes_unchanged(self, before):
        self.assertEqual(self._source_hashes(), before)

    def test_validates_xml_and_reports_valid_batch(self):
        report = validate_bronze_run(self.run_dir)

        self.assertEqual(report.status, "passed")
        self.assertEqual(report.run_id, "sample-run")
        self.assertEqual(report.batches[0].status, "valid")
        self.assertEqual(report.batches[0].xml_record_count, 2)
        self.assertEqual(report.batches[0].issues, ())

    def test_missing_batch_is_quarantined_without_moving_other_source_files(self):
        self.batch_path.unlink()
        before = self._source_hashes()

        report = validate_bronze_run(self.run_dir)

        self.assertEqual(report.status, "failed")
        self.assertEqual(report.batches[0].status, "quarantined")
        self.assertIn(
            "missing_file",
            {issue.code for issue in report.batches[0].issues},
        )
        self.assertTrue((self.run_dir / "manifest.json").is_file())
        self._assert_source_hashes_unchanged(before)

    def test_changed_batch_checksum_is_quarantined_and_left_in_place(self):
        changed_xml = self.xml_bytes.replace(
            b"<PMID>101</PMID>",
            b"<PMID>111</PMID>",
        ) + b" altered"
        self.batch_path.write_bytes(changed_xml)
        before = self._source_hashes()

        report = validate_bronze_run(self.run_dir)

        self.assertEqual(report.batches[0].status, "quarantined")
        self.assertEqual(
            {issue.code for issue in report.batches[0].issues},
            {"checksum_mismatch", "byte_count_mismatch"},
        )
        self.assertEqual(self.batch_path.read_bytes(), changed_xml)
        self._assert_source_hashes_unchanged(before)

    def test_malformed_xml_is_reported_without_changing_original_input(self):
        malformed_xml = b"<PubmedArticleSet>"
        self.batch_path.write_bytes(malformed_xml)
        self.manifest["batches"][0]["sha256"] = hashlib.sha256(
            malformed_xml
        ).hexdigest()
        self.manifest["batches"][0]["bytes"] = len(malformed_xml)
        self._write_manifest()
        before = self._source_hashes()

        report = validate_bronze_run(self.run_dir)

        self.assertEqual(report.batches[0].status, "quarantined")
        self.assertIn(
            "invalid_pubmed_xml",
            {issue.code for issue in report.batches[0].issues},
        )
        self.assertEqual(self.batch_path.read_bytes(), malformed_xml)
        self._assert_source_hashes_unchanged(before)

    def test_wrong_xml_root_is_reported(self):
        wrong_root_xml = b"<UnexpectedRoot />"
        self.batch_path.write_bytes(wrong_root_xml)
        self.manifest["batches"][0]["sha256"] = hashlib.sha256(
            wrong_root_xml
        ).hexdigest()
        self.manifest["batches"][0]["bytes"] = len(wrong_root_xml)
        self._write_manifest()
        before = self._source_hashes()

        report = validate_bronze_run(self.run_dir)

        self.assertEqual(report.batches[0].status, "quarantined")
        self.assertIn(
            "invalid_pubmed_xml",
            {issue.code for issue in report.batches[0].issues},
        )
        self._assert_source_hashes_unchanged(before)

    def test_pmid_set_mismatch_against_manifest_is_reported(self):
        changed_xml = self.xml_bytes.replace(b"<PMID>202</PMID>", b"<PMID>303</PMID>")
        self.batch_path.write_bytes(changed_xml)
        self.manifest["batches"][0]["sha256"] = hashlib.sha256(
            changed_xml
        ).hexdigest()
        self.manifest["batches"][0]["bytes"] = len(changed_xml)
        self._write_manifest()
        before = self._source_hashes()

        report = validate_bronze_run(self.run_dir)

        self.assertIn(
            "pmid_set_mismatch",
            {issue.code for issue in report.batches[0].issues},
        )
        self._assert_source_hashes_unchanged(before)

    def test_duplicate_pmid_in_batch_is_reported(self):
        duplicate_xml = self.xml_bytes.replace(
            b"<PMID>202</PMID>",
            b"<PMID>101</PMID>",
        )
        self.batch_path.write_bytes(duplicate_xml)
        self.manifest["batches"][0]["sha256"] = hashlib.sha256(
            duplicate_xml
        ).hexdigest()
        self.manifest["batches"][0]["bytes"] = len(duplicate_xml)
        self._write_manifest()
        before = self._source_hashes()

        report = validate_bronze_run(self.run_dir)

        self.assertIn(
            "duplicate_pmids",
            {issue.code for issue in report.batches[0].issues},
        )
        self._assert_source_hashes_unchanged(before)

    def test_incomplete_xml_record_set_is_quarantined(self):
        incomplete_xml = b"""<PubmedArticleSet>
          <PubmedArticle><MedlineCitation><PMID>101</PMID></MedlineCitation></PubmedArticle>
        </PubmedArticleSet>"""
        self.batch_path.write_bytes(incomplete_xml)
        self.manifest["batches"][0]["sha256"] = hashlib.sha256(
            incomplete_xml
        ).hexdigest()
        self.manifest["batches"][0]["bytes"] = len(incomplete_xml)
        self._write_manifest()
        before = self._source_hashes()

        report = validate_bronze_run(self.run_dir)

        self.assertEqual(report.batches[0].status, "quarantined")
        self.assertIn(
            "record_count_mismatch",
            {issue.code for issue in report.batches[0].issues},
        )
        self._assert_source_hashes_unchanged(before)

    def test_read_failure_is_reported_for_the_batch(self):
        inventory = build_inventory(self.run_dir)
        before = self._source_hashes()
        with patch.object(Path, "read_bytes", side_effect=PermissionError):
            report = validate_bronze_run(self.run_dir, inventory)

        self.assertEqual(report.batches[0].status, "quarantined")
        self.assertIn(
            "unreadable_file",
            {issue.code for issue in report.batches[0].issues},
        )
        self.assertTrue(self.batch_path.is_file())
        self._assert_source_hashes_unchanged(before)

    def test_inventory_read_failure_is_reported(self):
        inventory = build_inventory(self.run_dir)
        before = self._source_hashes()
        with patch(
            "data_engineering.bronze.validation.verify_inventory",
            side_effect=PermissionError,
        ):
            report = validate_bronze_run(self.run_dir, inventory)

        self.assertEqual(report.status, "failed")
        self.assertIn("inventory_unreadable", {issue.code for issue in report.run_issues})
        self.assertEqual(report.batches[0].status, "quarantined")
        self._assert_source_hashes_unchanged(before)

    def test_missing_run_sidecar_is_reported(self):
        summary_path = self.run_dir / "acquisition_summary.md"
        summary_path.unlink()
        before = self._source_hashes()

        report = validate_bronze_run(self.run_dir)

        self.assertIn("missing_run_file", {issue.code for issue in report.run_issues})
        self.assertIn(
            "run_not_eligible",
            {issue.code for issue in report.batches[0].issues},
        )
        self._assert_source_hashes_unchanged(before)

    def test_batch_manifest_status_not_completed_is_reported(self):
        self.manifest["batches"][0]["status"] = "pending"
        self.manifest["batches"][0]["resolved"] = False
        self._write_manifest()
        before = self._source_hashes()

        report = validate_bronze_run(self.run_dir)

        self.assertIn(
            "batch_inconsistent",
            {issue.code for issue in report.batches[0].issues},
        )
        self._assert_source_hashes_unchanged(before)

    def test_run_manifest_status_not_completed_quarantines_batches(self):
        self.manifest["status"] = "partial"
        self._write_manifest()
        before = self._source_hashes()

        report = validate_bronze_run(self.run_dir)

        self.assertIn(
            "inventory_inconsistent",
            {issue.code for issue in report.run_issues},
        )
        self.assertIn(
            "run_not_eligible",
            {issue.code for issue in report.batches[0].issues},
        )
        self._assert_source_hashes_unchanged(before)

    def test_extra_file_in_batches_is_reported_and_run_is_ineligible(self):
        extra_path = self.run_dir / "batches" / "extra.xml"
        extra_path.write_bytes(b"unexpected")
        before = self._source_hashes()

        report = validate_bronze_run(self.run_dir)

        self.assertIn("unexpected_file", {issue.code for issue in report.run_issues})
        self.assertIn(
            "run_not_eligible",
            {issue.code for issue in report.batches[0].issues},
        )
        self._assert_source_hashes_unchanged(before)

    def test_missing_run_directory_is_reported(self):
        missing_dir = self.root / "absent-run"
        before = self._source_hashes(missing_dir)

        report = validate_bronze_run(missing_dir)

        self.assertIn("inventory_unavailable", {issue.code for issue in report.run_issues})
        self.assertEqual(report.status, "failed")
        self.assertEqual(self._source_hashes(missing_dir), before)

    def test_cli_returns_nonzero_when_a_batch_is_quarantined(self):
        self.batch_path.unlink()
        before = self._source_hashes()

        result = main(
            [
                str(self.run_dir),
                "--report-root",
                str(self.root / "cli-reports"),
            ]
        )

        self.assertEqual(result, 1)
        self._assert_source_hashes_unchanged(before)

    def test_report_is_written_outside_the_immutable_run_folder(self):
        report = validate_bronze_run(self.run_dir)
        report_path = write_validation_report(report, self.root / "reports")

        self.assertTrue(report_path.is_file())
        self.assertNotEqual(report_path.parent, self.run_dir)
        self.assertEqual(
            json.loads(report_path.read_text(encoding="utf-8"))["status"],
            "passed",
        )
        self.assertEqual(
            {path.relative_to(self.run_dir).as_posix() for path in self.run_dir.rglob("*") if path.is_file()},
            {
                "manifest.json",
                "pmid_topics.jsonl",
                "acquisition_summary.md",
                "batches/efetch_000001.xml",
            },
        )


if __name__ == "__main__":
    unittest.main()
