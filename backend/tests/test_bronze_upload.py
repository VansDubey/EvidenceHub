import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from data_engineering.bronze.inventory import build_inventory
from data_engineering.bronze.upload import (
    DatabricksCli,
    UploadError,
    VolumeConfig,
    load_volume_config,
    upload_run,
)


class FakeDatabricksCli:
    def __init__(self):
        self.files = {}
        self.uploads = []
        self.directories = []

    def make_directory(self, remote_path):
        self.directories.append(remote_path)

    def list_files(self, remote_directory):
        prefix = remote_directory.rstrip("/") + "/"
        return {
            path: len(contents)
            for path, contents in self.files.items()
            if path.startswith(prefix) and "/" not in path[len(prefix) :]
        }

    def upload_file(self, local_path, remote_path):
        self.files[remote_path] = Path(local_path).read_bytes()
        self.uploads.append(remote_path)

    def remote_sha256(self, remote_path):
        contents = self.files[remote_path]
        return hashlib.sha256(contents).hexdigest(), len(contents)


class BronzeUploadTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.run_dir = self.root / "20261220T054033Z_b4b2487608"
        (self.run_dir / "batches").mkdir(parents=True)

        self.batch_payloads = []
        topic_rows = []
        for index in range(1, 5):
            pmid = str(1000 + index)
            filename = f"batches/efetch_{index:06d}.xml"
            content = f"<article><pmid>{pmid}</pmid></article>".encode()
            (self.run_dir / filename).write_bytes(content)
            self.batch_payloads.append(
                {
                    "batch_id": f"efetch_{index:06d}",
                    "file": filename,
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "bytes": len(content),
                    "record_count": 1,
                    "requested_pmids": [pmid],
                    "returned_pmids": [pmid],
                    "missing_pmids": [],
                    "status": "completed",
                    "resolved": True,
                }
            )
            topic_rows.append(
                json.dumps({"pmid": pmid, "topic_keys": ["hbb"]}) + "\n"
            )

        map_contents = "".join(topic_rows).encode()
        (self.run_dir / "pmid_topics.jsonl").write_bytes(map_contents)
        (self.run_dir / "acquisition_summary.md").write_text(
            "# Acquired run\n", encoding="utf-8"
        )
        self.manifest = {
            "run_id": self.run_dir.name,
            "configuration_fingerprint": "fingerprint",
            "status": "completed",
            "pmid_topics_file": "pmid_topics.jsonl",
            "pmid_topics_sha256": hashlib.sha256(map_contents).hexdigest(),
            "counts": {
                "records_fetched": 4,
                "records_with_abstracts": 4,
                "records_without_abstracts": 0,
                "unique_pmids": 4,
            },
            "batches": self.batch_payloads,
        }
        (self.run_dir / "manifest.json").write_text(
            json.dumps(self.manifest, sort_keys=True),
            encoding="utf-8",
        )
        self.config = VolumeConfig(
            catalog="workspace",
            schema="bronze",
            volume="pubmed_raw",
        )
        self.cli = FakeDatabricksCli()
        self.base_uri = (
            "dbfs:/Volumes/workspace/bronze/pubmed_raw/runs/"
            "20261220T054033Z_b4b2487608"
        )

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_limit_uploads_sidecars_and_only_first_three_batches(self):
        uploaded, skipped = upload_run(
            self.run_dir,
            self.config,
            self.cli,
            limit_batches=3,
        )

        self.assertEqual(uploaded, 6)
        self.assertEqual(skipped, 0)
        self.assertEqual(len(self.cli.uploads), 6)
        self.assertIn(self.base_uri + "/manifest.json", self.cli.files)
        self.assertIn(self.base_uri + "/pmid_topics.jsonl", self.cli.files)
        self.assertIn(self.base_uri + "/acquisition_summary.md", self.cli.files)
        self.assertIn(self.base_uri + "/batches/efetch_000003.xml", self.cli.files)
        self.assertNotIn(self.base_uri + "/batches/efetch_000004.xml", self.cli.files)

    def test_full_rerun_skips_same_size_files_and_uploads_remaining_batches(self):
        upload_run(self.run_dir, self.config, self.cli, limit_batches=3)
        first_upload_count = len(self.cli.uploads)

        uploaded, skipped = upload_run(self.run_dir, self.config, self.cli)

        self.assertEqual(uploaded, 1)
        self.assertEqual(skipped, 6)
        self.assertEqual(len(self.cli.uploads), first_upload_count + 1)
        self.assertIn(self.base_uri + "/batches/efetch_000004.xml", self.cli.files)

    def test_read_only_verification_writes_receipt_without_remote_writes(self):
        upload_run(self.run_dir, self.config, self.cli)
        prior_uploads = list(self.cli.uploads)
        prior_directories = list(self.cli.directories)
        receipt_path = self.root / "reports" / "upload_verification.json"

        uploaded, skipped = upload_run(
            self.run_dir,
            self.config,
            self.cli,
            verify_only=True,
            verification_receipt_path=receipt_path,
        )

        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        self.assertEqual((uploaded, skipped), (0, 7))
        self.assertEqual(self.cli.uploads, prior_uploads)
        self.assertEqual(self.cli.directories, prior_directories)
        self.assertEqual(receipt["run_id"], self.run_dir.name)
        self.assertEqual(len(receipt["files"]), 7)
        self.assertTrue(
            all(item["sha256_verified"] for item in receipt["files"])
        )

    def test_read_only_verification_fails_on_missing_file_without_upload(self):
        receipt_path = self.root / "reports" / "upload_verification.json"

        with self.assertRaisesRegex(UploadError, "missing during read-only"):
            upload_run(
                self.run_dir,
                self.config,
                self.cli,
                verify_only=True,
                verification_receipt_path=receipt_path,
            )

        self.assertEqual(self.cli.uploads, [])
        self.assertEqual(self.cli.directories, [])
        self.assertFalse(receipt_path.exists())

    def test_start_batch_uploads_from_requested_batch_and_keeps_sidecars(self):
        uploaded, skipped = upload_run(
            self.run_dir,
            self.config,
            self.cli,
            start_batch_id="efetch_000003",
        )

        self.assertEqual(uploaded, 5)
        self.assertEqual(skipped, 0)
        self.assertIn(self.base_uri + "/manifest.json", self.cli.files)
        self.assertIn(self.base_uri + "/pmid_topics.jsonl", self.cli.files)
        self.assertIn(self.base_uri + "/acquisition_summary.md", self.cli.files)
        self.assertNotIn(self.base_uri + "/batches/efetch_000001.xml", self.cli.files)
        self.assertNotIn(self.base_uri + "/batches/efetch_000002.xml", self.cli.files)
        self.assertIn(self.base_uri + "/batches/efetch_000003.xml", self.cli.files)
        self.assertIn(self.base_uri + "/batches/efetch_000004.xml", self.cli.files)

    def test_start_batch_must_exist_in_manifest(self):
        with self.assertRaisesRegex(UploadError, "--start-batch"):
            upload_run(
                self.run_dir,
                self.config,
                self.cli,
                start_batch_id="efetch_000005",
            )

    def test_same_size_but_wrong_remote_content_fails_sha256_verification(self):
        inventory = build_inventory(self.run_dir)
        first_batch = inventory.batches[0]
        remote_path = self.base_uri + "/" + first_batch.relative_path
        self.cli.files[remote_path] = b"x" * first_batch.bytes

        with self.assertRaisesRegex(UploadError, "SHA-256 verification failed"):
            upload_run(self.run_dir, self.config, self.cli, limit_batches=1)

        self.assertNotIn(remote_path, self.cli.uploads)

    def test_existing_remote_file_with_different_size_is_not_overwritten(self):
        inventory = build_inventory(self.run_dir)
        first_batch = inventory.batches[0]
        remote_path = self.base_uri + "/" + first_batch.relative_path
        self.cli.files[remote_path] = b"different length"

        with self.assertRaisesRegex(UploadError, "refusing to overwrite"):
            upload_run(self.run_dir, self.config, self.cli, limit_batches=1)

        self.assertNotIn(remote_path, self.cli.uploads)

    def test_config_uses_catalog_schema_and_volume_from_json(self):
        config_path = self.root / "upload.json"
        config_path.write_text(
            json.dumps(
                {
                    "catalog": "workspace",
                    "schema": "bronze",
                    "volume": "pubmed_raw",
                }
            ),
            encoding="utf-8",
        )

        self.assertEqual(
            load_volume_config(config_path),
            self.config,
        )

    def test_cli_parses_databricks_json_listing_with_name_and_is_directory(self):
        cli = DatabricksCli()
        response = Mock(
            returncode=0,
            stdout=json.dumps(
                [
                    {
                        "name": "dbfs:/Volumes/workspace/bronze/pubmed_raw/runs/batches",
                        "is_directory": True,
                        "size": 0,
                    },
                    {
                        "name": (
                            "dbfs:/Volumes/workspace/bronze/pubmed_raw/runs/"
                            "batches/efetch_000001.xml"
                        ),
                        "is_directory": False,
                        "size": 123,
                    },
                ]
            ).encode("utf-8"),
        )

        with patch("data_engineering.bronze.upload.subprocess.run", return_value=response):
            listing = cli.list_files("dbfs:/Volumes/workspace/bronze/pubmed_raw/runs")

        self.assertEqual(
            listing,
            {
                (
                    "dbfs:/Volumes/workspace/bronze/pubmed_raw/runs/"
                    "batches/efetch_000001.xml"
                ): 123
            },
        )

    def test_remote_sha256_retries_transient_cli_read_failure(self):
        class FakeProcess:
            def __init__(self, return_code, output=b""):
                self.stdout = io.BytesIO(output)
                self.return_code = return_code

            def wait(self):
                return self.return_code

        cli = DatabricksCli()
        with (
            patch(
                "data_engineering.bronze.upload.subprocess.Popen",
                side_effect=[
                    FakeProcess(1),
                    FakeProcess(0, b"verified remote bytes"),
                ],
            ) as popen,
            patch("data_engineering.bronze.upload.time.sleep") as sleep,
        ):
            checksum, byte_count = cli.remote_sha256("dbfs:/volume/file.xml")

        self.assertEqual(
            checksum,
            hashlib.sha256(b"verified remote bytes").hexdigest(),
        )
        self.assertEqual(byte_count, len(b"verified remote bytes"))
        self.assertEqual(popen.call_count, 2)
        sleep.assert_called_once_with(1)


if __name__ == "__main__":
    unittest.main()
