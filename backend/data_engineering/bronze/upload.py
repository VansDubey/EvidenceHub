from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO, Sequence

from data_engineering.bronze.inventory import (
    BronzeInventory,
    BronzeInventoryError,
    build_inventory,
    verify_inventory,
)


DEFAULT_RUN_ID = "20261220T054033Z_b4b2487608"
DEFAULT_CONFIG_PATH = Path(__file__).with_name("databricks_upload_config.json")
HASH_CHUNK_SIZE = 1024 * 1024


class UploadError(RuntimeError):
    """Raised when an upload or remote verification cannot be completed safely."""


@dataclass(frozen=True)
class VolumeConfig:
    catalog: str
    schema: str
    volume: str


@dataclass(frozen=True)
class UploadFile:
    relative_path: str
    local_path: Path
    expected_sha256: str
    expected_bytes: int


def _validate_path_segment(value: str, name: str) -> str:
    if not value or value in {".", ".."} or "/" in value or "\\" in value:
        raise UploadError(f"Invalid {name} in Databricks upload configuration.")
    return value


def load_volume_config(config_path: Path) -> VolumeConfig:
    try:
        config: Any = json.loads(Path(config_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise UploadError(
            f"Cannot read Databricks upload config ({type(error).__name__})."
        ) from error
    if not isinstance(config, dict):
        raise UploadError("Databricks upload config must be a JSON object.")

    values = {}
    for key in ("catalog", "schema", "volume"):
        value = config.get(key)
        if not isinstance(value, str):
            raise UploadError(f"Databricks upload config requires {key!r}.")
        values[key] = _validate_path_segment(value, key)
    return VolumeConfig(**values)


def _stream_sha256(source: BinaryIO) -> tuple[str, int]:
    digest = hashlib.sha256()
    byte_count = 0
    while True:
        chunk = source.read(HASH_CHUNK_SIZE)
        if not chunk:
            break
        digest.update(chunk)
        byte_count += len(chunk)
    return digest.hexdigest(), byte_count


def _local_upload_files(
    run_dir: Path,
    inventory: BronzeInventory,
    limit_batches: int | None,
    start_batch_id: str | None,
) -> tuple[UploadFile, ...]:
    batches = inventory.batches
    if start_batch_id is not None:
        start_index = next(
            (
                index
                for index, batch in enumerate(batches)
                if batch.batch_id == start_batch_id
            ),
            None,
        )
        if start_index is None:
            raise UploadError(
                f"--start-batch does not match a batch in the local manifest: "
                f"{start_batch_id}."
            )
        batches = batches[start_index:]
    if limit_batches is not None:
        if limit_batches < 1:
            raise UploadError("--limit-batches must be greater than zero.")
        batches = batches[:limit_batches]

    selected = [
        ("manifest.json", run_dir / "manifest.json", inventory.run.source_manifest_sha256),
        (
            inventory.run.pmid_topics_file,
            run_dir / inventory.run.pmid_topics_file,
            inventory.run.pmid_topics_sha256,
        ),
        (
            "acquisition_summary.md",
            run_dir / "acquisition_summary.md",
            inventory.run.acquisition_summary_sha256,
        ),
    ]
    selected.extend(
        (batch.relative_path, run_dir / batch.relative_path, batch.sha256)
        for batch in batches
    )

    files = []
    for relative_path, local_path, expected_sha256 in selected:
        if expected_sha256 is None:
            raise UploadError(f"Cannot upload missing or unverified file: {relative_path}")
        try:
            with local_path.open("rb") as source:
                actual_sha256, actual_bytes = _stream_sha256(source)
        except OSError as error:
            raise UploadError(
                f"Cannot read local upload file {relative_path} ({type(error).__name__})."
            ) from error
        if actual_sha256 != expected_sha256:
            raise UploadError(f"Local checksum changed for {relative_path}.")
        files.append(
            UploadFile(
                relative_path=relative_path,
                local_path=local_path,
                expected_sha256=actual_sha256,
                expected_bytes=actual_bytes,
            )
        )
    return tuple(files)


class DatabricksCli:
    def __init__(
        self,
        executable: str = "databricks",
        profile: str | None = None,
    ) -> None:
        self.executable = executable
        self.profile = profile or os.environ.get("DATABRICKS_CONFIG_PROFILE")

    def _base_command(self) -> list[str]:
        command = [self.executable]
        if self.profile:
            command.extend(["--profile", self.profile])
        return command

    def _run(self, arguments: Sequence[str], *, capture_stdout: bool = False) -> bytes:
        try:
            result = subprocess.run(
                self._base_command() + list(arguments),
                check=False,
                stdout=subprocess.PIPE if capture_stdout else subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as error:
            raise UploadError(
                f"Could not run Databricks CLI ({type(error).__name__}); "
                "install the CLI and configure authentication first."
            ) from error
        if result.returncode != 0:
            raise UploadError(
                "Databricks CLI operation failed "
                f"(exit code {result.returncode}); output was suppressed."
            )
        return result.stdout or b""

    def make_directory(self, remote_path: str) -> None:
        self._run(["fs", "mkdir", remote_path])

    def list_files(self, remote_directory: str) -> dict[str, int]:
        raw_output = self._run(
            [
                "--output",
                "json",
                "fs",
                "ls",
                remote_directory,
                "--long",
                "--absolute",
            ],
            capture_stdout=True,
        )
        try:
            payload: Any = json.loads(raw_output.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise UploadError("Databricks CLI returned an unreadable file listing.") from error

        entries = payload.get("files") if isinstance(payload, dict) else payload
        if not isinstance(entries, list):
            raise UploadError("Databricks CLI file listing has an unexpected shape.")
        files = {}
        for entry in entries:
            if not isinstance(entry, dict):
                raise UploadError("Databricks CLI file listing has an invalid entry.")
            if entry.get("is_dir", entry.get("is_directory")) is True:
                continue
            remote_path = entry.get("path") or entry.get("name")
            byte_count = entry.get("file_size", entry.get("size"))
            if not isinstance(remote_path, str) or not isinstance(byte_count, int):
                raise UploadError(
                    "Databricks CLI file listing is missing path or file size."
                )
            files[remote_path.rstrip("/")] = byte_count
        return files

    def upload_file(self, local_path: Path, remote_path: str) -> None:
        self._run(["fs", "cp", str(local_path), remote_path])

    def remote_sha256(self, remote_path: str) -> tuple[str, int]:
        command = self._base_command() + ["fs", "cat", remote_path]
        for attempt in range(3):
            try:
                process = subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
            except OSError as error:
                raise UploadError(
                    f"Could not stream remote file using Databricks CLI "
                    f"({type(error).__name__})."
                ) from error
            if process.stdout is None:
                process.kill()
                raise UploadError(
                    "Databricks CLI did not expose a remote file stream."
                )
            try:
                digest, byte_count = _stream_sha256(process.stdout)
            finally:
                process.stdout.close()
            return_code = process.wait()
            if return_code == 0:
                return digest, byte_count
            if attempt < 2:
                time.sleep(2**attempt)

        raise UploadError(
            f"Databricks CLI could not read remote file {remote_path} "
            f"(exit code {return_code}) after 3 attempts; output was suppressed."
        )


def _remote_uri(base_uri: str, relative_path: str) -> str:
    parts = Path(relative_path).parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise UploadError("Inventory contains an unsafe relative file path.")
    return base_uri.rstrip("/") + "/" + "/".join(parts)


def _write_verification_receipt(
    receipt_path: Path,
    run_id: str,
    verified_files: Sequence[UploadFile],
) -> Path:
    project_root = Path(__file__).resolve().parents[3]
    raw_root = (project_root / "data" / "raw" / "pubmed").resolve()
    receipt_path = Path(receipt_path).resolve()
    if receipt_path == raw_root or raw_root in receipt_path.parents:
        raise UploadError(
            "Verification receipts must be written outside data/raw/pubmed/."
        )

    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    verified_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    receipt = {
        "schema_version": 1,
        "run_id": run_id,
        "verified_at_utc": verified_at,
        "files": [
            {
                "relative_path": file.relative_path.replace("\\", "/"),
                "sha256": file.expected_sha256,
                "bytes": file.expected_bytes,
                "sha256_verified": True,
            }
            for file in verified_files
        ],
    }
    encoded = (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8")
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=receipt_path.parent,
            prefix=f".{receipt_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            temporary_file.write(encoded)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, receipt_path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return receipt_path


def upload_run(
    run_dir: Path,
    config: VolumeConfig,
    cli: DatabricksCli,
    *,
    limit_batches: int | None = None,
    start_batch_id: str | None = None,
    verify_only: bool = False,
    verification_receipt_path: Path | None = None,
) -> tuple[int, int]:
    run_dir = Path(run_dir).resolve()
    inventory = build_inventory(run_dir)
    local_verification = verify_inventory(run_dir, inventory)
    if not local_verification.passed:
        raise UploadError("Local Bronze inventory verification failed; upload stopped.")

    files = _local_upload_files(
        run_dir,
        inventory,
        limit_batches,
        start_batch_id,
    )
    for file in files:
        if Path(file.relative_path).is_absolute() or ".." in Path(
            file.relative_path
        ).parts:
            raise UploadError("Inventory contains an unsafe relative file path.")
    if verification_receipt_path is not None:
        project_root = Path(__file__).resolve().parents[3]
        raw_root = (project_root / "data" / "raw" / "pubmed").resolve()
        resolved_receipt = Path(verification_receipt_path).resolve()
        if resolved_receipt == raw_root or raw_root in resolved_receipt.parents:
            raise UploadError(
                "Verification receipts must be written outside data/raw/pubmed/."
            )

    base_uri = (
        f"dbfs:/Volumes/{config.catalog}/{config.schema}/{config.volume}"
        f"/runs/{inventory.run.run_id}"
    )
    if not verify_only:
        cli.make_directory(base_uri)
        cli.make_directory(base_uri + "/batches")
    listings = {
        base_uri: cli.list_files(base_uri),
        base_uri + "/batches": cli.list_files(base_uri + "/batches"),
    }

    uploaded = 0
    skipped = 0
    verified_files = []
    for file in files:
        remote_path = _remote_uri(base_uri, file.relative_path)
        parent = remote_path.rsplit("/", 1)[0]
        remote_size = listings[parent].get(remote_path)
        if remote_size is not None:
            if remote_size != file.expected_bytes:
                raise UploadError(
                    f"Existing remote file has a different size; refusing to "
                    f"overwrite {file.relative_path}."
                )
            skipped += 1
        else:
            if verify_only:
                raise UploadError(
                    f"Remote file is missing during read-only verification: "
                    f"{file.relative_path}."
                )
            cli.upload_file(file.local_path, remote_path)
            uploaded += 1

        remote_sha256, remote_bytes = cli.remote_sha256(remote_path)
        if remote_bytes != file.expected_bytes:
            raise UploadError(f"Remote size verification failed for {file.relative_path}.")
        if remote_sha256 != file.expected_sha256:
            raise UploadError(
                f"Remote SHA-256 verification failed for {file.relative_path}."
            )
        verified_files.append(file)

    if verification_receipt_path is not None:
        _write_verification_receipt(
            verification_receipt_path,
            inventory.run.run_id,
            verified_files,
        )
    return uploaded, skipped


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Upload and verify immutable PubMed Bronze run files."
    )
    parser.add_argument(
        "--run-dir",
        type=Path,
        default=Path(__file__).resolve().parents[3]
        / "data"
        / "raw"
        / "pubmed"
        / "runs"
        / DEFAULT_RUN_ID,
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--cli", default="databricks", help="Databricks CLI executable.")
    parser.add_argument(
        "--profile",
        help="Optional Databricks CLI profile; otherwise CLI's configured default is used.",
    )
    parser.add_argument(
        "--limit-batches",
        type=int,
        help="Upload only the first N XML batches (sidecar files are always included).",
    )
    parser.add_argument(
        "--start-batch",
        help=(
            "Resume XML uploads from this manifest batch ID; earlier batches are "
            "not checked (sidecar files are always included)."
        ),
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Read and hash all selected remote files without uploading or creating directories.",
    )
    parser.add_argument(
        "--verification-receipt",
        type=Path,
        help="Write an atomic local receipt after every selected file passes SHA-256 verification.",
    )
    args = parser.parse_args(argv)
    if args.verify_only and args.verification_receipt is None:
        parser.error("--verify-only requires --verification-receipt.")

    try:
        config = load_volume_config(args.config)
        cli = DatabricksCli(args.cli, args.profile)
        uploaded, skipped = upload_run(
            args.run_dir,
            config,
            cli,
            limit_batches=args.limit_batches,
            start_batch_id=args.start_batch,
            verify_only=args.verify_only,
            verification_receipt_path=args.verification_receipt,
        )
        if args.verify_only:
            print(
                f"Read-only verification passed for run {args.run_dir.name}: "
                f"{skipped} files checked (same size and SHA-256 verified)."
            )
        else:
            print(
                f"Upload verified for run {args.run_dir.name}: "
                f"{uploaded} uploaded, {skipped} skipped (same size and SHA-256 verified)."
            )
        return 0
    except (BronzeInventoryError, UploadError) as error:
        print(f"Upload failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
