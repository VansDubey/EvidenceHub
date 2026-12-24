from __future__ import annotations

import json
import re
import importlib
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Sequence


class LedgerError(ValueError):
    """Raised when ledger inputs cannot be reconciled safely."""


@dataclass(frozen=True)
class BronzeLedgerConfig:
    catalog: str
    schema: str
    volume: str
    run_inventory_table: str
    batch_inventory_table: str
    registration_receipts_directory: str


@dataclass(frozen=True)
class RunLedgerRow:
    run_id: str
    configuration_fingerprint: str
    pmid_topics_file: str
    pmid_topics_sha256: str
    unique_pmids: int
    records_with_abstracts: int
    source_manifest_sha256: str
    batch_count: int
    landed_at: str


@dataclass(frozen=True)
class BatchLedgerRow:
    run_id: str
    batch_id: str
    relative_path: str
    volume_path: str
    sha256: str
    bytes: int
    requested_pmid_count: int
    returned_pmid_count: int
    missing_pmid_count: int
    status: str
    resolved: bool
    landed_at: str


@dataclass(frozen=True)
class LedgerRegistrationPlan:
    run_id: str
    run_row: RunLedgerRow | None
    batch_rows: tuple[BatchLedgerRow, ...]
    expected_batch_ids: tuple[str, ...]
    registered_count: int
    missing_count: int
    mismatched_count: int
    unverified_count: int
    duplicate_input_count: int
    issues: tuple[str, ...]


@dataclass(frozen=True)
class LocalLedgerCounts:
    run_rows: int
    batch_rows: int


def _required_text(mapping: Mapping[str, object], key: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise LedgerError(f"Ledger input field {key!r} must be non-empty text.")
    return value


def _required_count(mapping: Mapping[str, object], key: str) -> int:
    value = mapping.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise LedgerError(f"Ledger input field {key!r} must be a non-negative integer.")
    return value


def _identifier(value: object, key: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise LedgerError(f"Ledger config field {key!r} must be a SQL identifier.")
    return value


def load_ledger_config(config_path: Path) -> BronzeLedgerConfig:
    try:
        payload = json.loads(Path(config_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise LedgerError(
            f"Cannot read Bronze ledger config ({type(error).__name__})."
        ) from error
    if not isinstance(payload, dict):
        raise LedgerError("Bronze ledger config must be a JSON object.")

    segments = {}
    for key in ("catalog", "schema", "volume", "registration_receipts_directory"):
        segments[key] = _required_text(payload, key)
        if (
            segments[key] in {".", ".."}
            or "/" in segments[key]
            or "\\" in segments[key]
        ):
            raise LedgerError(f"Ledger config field {key!r} is not a safe path segment.")
    return BronzeLedgerConfig(
        catalog=segments["catalog"],
        schema=segments["schema"],
        volume=segments["volume"],
        run_inventory_table=_identifier(
            payload.get("run_inventory_table"),
            "run_inventory_table",
        ),
        batch_inventory_table=_identifier(
            payload.get("batch_inventory_table"),
            "batch_inventory_table",
        ),
        registration_receipts_directory=segments[
            "registration_receipts_directory"
        ],
    )


def _canonical_volume_path(path: str) -> str:
    normalized = path.replace("\\", "/")
    if normalized.startswith("dbfs:"):
        normalized = normalized[len("dbfs:") :]
    if re.match(r"^[A-Za-z]:/", normalized):
        normalized = "/" + normalized
    if not normalized.startswith("/"):
        normalized = "/" + normalized
    return normalized.rstrip("/")


def _safe_relative_path(path: object) -> str:
    if not isinstance(path, str) or not path.strip():
        raise LedgerError("Batch relative_path must be non-empty text.")
    normalized = path.replace("\\", "/")
    pieces = normalized.split("/")
    if normalized.startswith("/") or any(piece in {"", ".", ".."} for piece in pieces):
        raise LedgerError("Batch relative_path must stay inside the run folder.")
    return "/".join(pieces)


def _receipt_files(receipt: Mapping[str, object], run_id: str) -> dict[str, Mapping[str, object]]:
    if receipt.get("run_id") != run_id:
        raise LedgerError("Upload verification receipt belongs to a different run.")
    files = receipt.get("files")
    if not isinstance(files, list):
        raise LedgerError("Upload verification receipt must contain a files list.")
    by_path: dict[str, Mapping[str, object]] = {}
    for item in files:
        if not isinstance(item, dict):
            raise LedgerError("Upload verification receipt contains an invalid entry.")
        relative_path = _safe_relative_path(item.get("relative_path"))
        prior = by_path.get(relative_path)
        if prior is not None and dict(prior) != item:
            raise LedgerError(
                f"Upload verification receipt has conflicting entries for {relative_path}."
            )
        by_path[relative_path] = item
    return by_path


def _volume_files(volume_file_sizes: Mapping[str, object]) -> dict[str, int]:
    result: dict[str, int] = {}
    for path, size in volume_file_sizes.items():
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise LedgerError(f"Volume file size for {path!r} is invalid.")
        normalized = _canonical_volume_path(path)
        if normalized in result and result[normalized] != size:
            raise LedgerError(f"Volume listing has conflicting sizes for {normalized}.")
        result[normalized] = size
    return result


def _receipt_matches(
    relative_path: str,
    expected_sha256: str | None,
    expected_bytes: int | None,
    volume_path: str,
    volume_files: Mapping[str, int],
    receipt_files: Mapping[str, Mapping[str, object]],
) -> str:
    remote_path = _canonical_volume_path(volume_path)
    if remote_path not in volume_files:
        return "missing"
    if expected_bytes is None or volume_files[remote_path] != expected_bytes:
        return "mismatched"
    receipt = receipt_files.get(relative_path)
    if receipt is None or receipt.get("sha256_verified") is not True:
        return "unverified"
    receipt_sha = receipt.get("sha256")
    receipt_bytes = receipt.get("bytes")
    if (
        not isinstance(receipt_sha, str)
        or (
            expected_sha256 is not None
            and receipt_sha != expected_sha256
        )
        or isinstance(receipt_bytes, bool)
        or not isinstance(receipt_bytes, int)
        or receipt_bytes != expected_bytes
    ):
        return "mismatched"
    return "registered"


def _normalize_batch(batch: Mapping[str, object], run_id: str) -> dict[str, object]:
    if batch.get("run_id", run_id) != run_id:
        raise LedgerError("Batch inventory row belongs to a different run.")
    relative_path = _safe_relative_path(batch.get("relative_path"))
    sha256 = batch.get("sha256")
    bytes_value = batch.get("bytes")
    counts = {
        key: _required_count(batch, key)
        for key in (
            "requested_pmid_count",
            "returned_pmid_count",
            "missing_pmid_count",
        )
    }
    if counts["requested_pmid_count"] != (
        counts["returned_pmid_count"] + counts["missing_pmid_count"]
    ):
        raise LedgerError(
            "Batch requested_pmid_count must equal returned plus missing counts."
        )
    return {
        "run_id": run_id,
        "batch_id": _required_text(batch, "batch_id"),
        "relative_path": relative_path,
        "sha256": sha256 if isinstance(sha256, str) else None,
        "bytes": (
            bytes_value
            if isinstance(bytes_value, int) and not isinstance(bytes_value, bool)
            else None
        ),
        **counts,
        "status": _required_text(batch, "status"),
        "resolved": batch.get("resolved") is True,
    }


def build_ledger_plan(
    run_record: Mapping[str, object],
    batch_records: Sequence[Mapping[str, object]],
    volume_file_sizes: Mapping[str, object],
    upload_receipt: Mapping[str, object],
    volume_run_path: str,
    landed_at: str,
) -> LedgerRegistrationPlan:
    """Build verified run/batch rows without performing storage writes."""
    run_id = _required_text(run_record, "run_id")
    if "/" in run_id or "\\" in run_id:
        raise LedgerError("run_id must not contain path separators.")
    if not isinstance(landed_at, str):
        raise LedgerError("landed_at must be an ISO-8601 timestamp.")
    try:
        parsed_landed_at = datetime.fromisoformat(
            landed_at.replace("Z", "+00:00")
        )
    except ValueError as error:
        raise LedgerError("landed_at must be an ISO-8601 timestamp.") from error
    if parsed_landed_at.tzinfo is None:
        raise LedgerError("landed_at must include a UTC offset.")
    landed_at = (
        parsed_landed_at.astimezone(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )

    volume_run_path = _canonical_volume_path(volume_run_path)
    if not volume_run_path.endswith(f"/{run_id}"):
        raise LedgerError("volume_run_path must point to the selected run.")
    volume_files = _volume_files(volume_file_sizes)
    receipt_files = _receipt_files(upload_receipt, run_id)

    unique_batches: dict[str, dict[str, object]] = {}
    conflicts: set[str] = set()
    duplicate_input_count = 0
    for raw_batch in batch_records:
        batch = _normalize_batch(raw_batch, run_id)
        batch_id = str(batch["batch_id"])
        prior = unique_batches.get(batch_id)
        if prior is None:
            unique_batches[batch_id] = batch
        else:
            duplicate_input_count += 1
            if prior != batch:
                conflicts.add(batch_id)

    expected_batch_ids = tuple(unique_batches)
    batch_rows = []
    missing_count = 0
    mismatched_count = 0
    unverified_count = 0
    issues = []
    for batch_id, batch in unique_batches.items():
        if batch_id in conflicts:
            mismatched_count += 1
            issues.append(f"Conflicting duplicate input rows for batch {batch_id}.")
            continue
        relative_path = str(batch["relative_path"])
        volume_path = _canonical_volume_path(
            volume_run_path + "/" + relative_path
        )
        receipt_status = _receipt_matches(
            relative_path,
            batch["sha256"] if isinstance(batch["sha256"], str) else None,
            batch["bytes"] if isinstance(batch["bytes"], int) else None,
            volume_path,
            volume_files,
            receipt_files,
        )
        if receipt_status == "missing":
            missing_count += 1
            continue
        if receipt_status == "mismatched":
            mismatched_count += 1
            issues.append(f"Volume or receipt metadata mismatched for {relative_path}.")
            continue
        if receipt_status == "unverified":
            unverified_count += 1
            issues.append(f"Local uploader SHA-256 verification is missing for {relative_path}.")
            continue
        batch_rows.append(
            BatchLedgerRow(
                run_id=run_id,
                batch_id=batch_id,
                relative_path=relative_path,
                volume_path=volume_path,
                sha256=str(batch["sha256"]),
                bytes=int(batch["bytes"]),
                requested_pmid_count=int(batch["requested_pmid_count"]),
                returned_pmid_count=int(batch["returned_pmid_count"]),
                missing_pmid_count=int(batch["missing_pmid_count"]),
                status=str(batch["status"]),
                resolved=bool(batch["resolved"]),
                landed_at=landed_at,
            )
        )

    sidecar_paths = {
        "manifest.json": run_record.get("source_manifest_sha256"),
        str(run_record.get("pmid_topics_file", "")): run_record.get(
            "pmid_topics_sha256"
        ),
        "acquisition_summary.md": None,
    }
    sidecars_verified = True
    for relative_path, expected_sha in sidecar_paths.items():
        try:
            relative_path = _safe_relative_path(relative_path)
        except LedgerError:
            sidecars_verified = False
            issues.append("Run sidecar path is invalid.")
            continue
        sidecar_path = _canonical_volume_path(
            volume_run_path + "/" + relative_path
        )
        sidecar_status = _receipt_matches(
            relative_path,
            expected_sha if isinstance(expected_sha, str) else None,
            (
                int(receipt_files[relative_path]["bytes"])
                if relative_path in receipt_files
                and isinstance(receipt_files[relative_path].get("bytes"), int)
                and not isinstance(receipt_files[relative_path].get("bytes"), bool)
                else None
            ),
            sidecar_path,
            volume_files,
            receipt_files,
        )
        if sidecar_status != "registered":
            sidecars_verified = False
            issues.append(f"Run sidecar is {sidecar_status}: {relative_path}.")

    returned_total = sum(
        int(batch["returned_pmid_count"])
        for batch in unique_batches.values()
        if batch["batch_id"] not in conflicts
    )
    unique_pmids = _required_count(run_record, "unique_pmids")
    records_with_abstracts = _required_count(run_record, "records_with_abstracts")
    if returned_total != unique_pmids:
        issues.append(
            "Run unique_pmids does not equal the sum of batch returned_pmid_count."
        )
    if records_with_abstracts > unique_pmids:
        issues.append("Run records_with_abstracts exceeds unique_pmids.")
    if run_record.get("status", "completed") != "completed":
        issues.append("Run manifest status is not completed.")
    if conflicts:
        issues.append("Conflicting duplicate batch rows prevent run registration.")

    all_batches_registered = (
        len(batch_rows) == len(unique_batches)
        and not missing_count
        and not mismatched_count
        and not unverified_count
    )
    run_row = None
    if (
        all_batches_registered
        and sidecars_verified
        and returned_total == unique_pmids
        and records_with_abstracts <= unique_pmids
        and run_record.get("status", "completed") == "completed"
        and not conflicts
    ):
        run_row = RunLedgerRow(
            run_id=run_id,
            configuration_fingerprint=_required_text(
                run_record,
                "configuration_fingerprint",
            ),
            pmid_topics_file=_required_text(run_record, "pmid_topics_file"),
            pmid_topics_sha256=_required_text(run_record, "pmid_topics_sha256"),
            unique_pmids=unique_pmids,
            records_with_abstracts=records_with_abstracts,
            source_manifest_sha256=_required_text(
                run_record,
                "source_manifest_sha256",
            ),
            batch_count=len(batch_rows),
            landed_at=landed_at,
        )

    return LedgerRegistrationPlan(
        run_id=run_id,
        run_row=run_row,
        batch_rows=tuple(batch_rows),
        expected_batch_ids=expected_batch_ids,
        registered_count=len(batch_rows),
        missing_count=missing_count,
        mismatched_count=mismatched_count,
        unverified_count=unverified_count,
        duplicate_input_count=duplicate_input_count,
        issues=tuple(issues),
    )


def build_local_ledger_plan(
    run_dir: Path,
    upload_receipt: Mapping[str, object],
    landed_at: str,
) -> LedgerRegistrationPlan:
    """Build the same registration plan using a verified local run as the file listing."""
    from .inventory import build_inventory, verify_inventory

    run_dir = Path(run_dir).resolve()
    inventory = build_inventory(run_dir)
    verification = verify_inventory(run_dir, inventory)
    if not verification.passed:
        raise LedgerError(
            "Local fallback requires a fully verified Bronze run "
            f"({len(verification.checksum_mismatches)} checksum mismatch(es), "
            f"{len(verification.missing_files)} missing file(s))."
        )
    try:
        manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise LedgerError(
            f"Cannot read local run manifest ({type(error).__name__})."
        ) from error
    if not isinstance(manifest, dict):
        raise LedgerError("Local run manifest must be a JSON object.")

    run_record = asdict(inventory.run)
    run_record["status"] = manifest.get("status")
    batch_records = [asdict(batch) for batch in inventory.batches]
    volume_file_sizes = {
        path.as_posix(): path.stat().st_size
        for path in run_dir.rglob("*")
        if path.is_file()
    }
    return build_ledger_plan(
        run_record=run_record,
        batch_records=batch_records,
        volume_file_sizes=volume_file_sizes,
        upload_receipt=upload_receipt,
        volume_run_path=run_dir.as_posix(),
        landed_at=landed_at,
    )


def _validate_table_name(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise LedgerError("Local ledger table names must be simple SQL identifiers.")
    return f'"{value}"'


def write_local_duckdb_ledger(
    plan: LedgerRegistrationPlan,
    database_path: Path,
    run_table: str = "bronze_run_inventory",
    batch_table: str = "bronze_batch_inventory",
) -> LocalLedgerCounts:
    """Replace this run's local DuckDB snapshot using the shared registration plan."""
    try:
        duckdb = importlib.import_module("duckdb")
    except ImportError as error:
        raise LedgerError(
            "The local DuckDB fallback requires the optional 'duckdb' package."
        ) from error

    if (
        plan.run_row is None
        or plan.registered_count != len(plan.expected_batch_ids)
        or plan.missing_count
        or plan.mismatched_count
        or plan.unverified_count
        or plan.duplicate_input_count
    ):
        raise LedgerError(
            "Cannot persist an incomplete or inconsistent Bronze registration plan."
        )

    run_table_sql = _validate_table_name(run_table)
    batch_table_sql = _validate_table_name(batch_table)
    database_path = Path(database_path)
    database_path.parent.mkdir(parents=True, exist_ok=True)

    connection = duckdb.connect(str(database_path))
    try:
        connection.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {run_table_sql} (
                run_id VARCHAR PRIMARY KEY,
                configuration_fingerprint VARCHAR NOT NULL,
                pmid_topics_file VARCHAR NOT NULL,
                pmid_topics_sha256 VARCHAR NOT NULL,
                unique_pmids BIGINT NOT NULL,
                records_with_abstracts BIGINT NOT NULL,
                source_manifest_sha256 VARCHAR NOT NULL,
                batch_count BIGINT NOT NULL,
                landed_at TIMESTAMP NOT NULL
            )
            """
        )
        connection.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {batch_table_sql} (
                run_id VARCHAR NOT NULL,
                batch_id VARCHAR NOT NULL,
                relative_path VARCHAR NOT NULL,
                volume_path VARCHAR NOT NULL,
                sha256 VARCHAR NOT NULL,
                "bytes" BIGINT NOT NULL,
                requested_pmid_count BIGINT NOT NULL,
                returned_pmid_count BIGINT NOT NULL,
                missing_pmid_count BIGINT NOT NULL,
                status VARCHAR NOT NULL,
                resolved BOOLEAN NOT NULL,
                landed_at TIMESTAMP NOT NULL,
                PRIMARY KEY (run_id, batch_id)
            )
            """
        )
        connection.execute("BEGIN TRANSACTION")
        try:
            connection.execute(
                f"DELETE FROM {run_table_sql} WHERE run_id = ?",
                [plan.run_id],
            )
            connection.execute(
                f"DELETE FROM {batch_table_sql} WHERE run_id = ?",
                [plan.run_id],
            )
            if plan.run_row is not None:
                row = plan.run_row
                connection.execute(
                    f"INSERT INTO {run_table_sql} VALUES (?, ?, ?, ?, ?, ?, ?, ?, CAST(? AS TIMESTAMP))",
                    [
                        row.run_id,
                        row.configuration_fingerprint,
                        row.pmid_topics_file,
                        row.pmid_topics_sha256,
                        row.unique_pmids,
                        row.records_with_abstracts,
                        row.source_manifest_sha256,
                        row.batch_count,
                        row.landed_at,
                    ],
                )
            if plan.batch_rows:
                connection.executemany(
                    f"INSERT INTO {batch_table_sql} VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CAST(? AS TIMESTAMP))",
                    [
                        [
                            row.run_id,
                            row.batch_id,
                            row.relative_path,
                            row.volume_path,
                            row.sha256,
                            row.bytes,
                            row.requested_pmid_count,
                            row.returned_pmid_count,
                            row.missing_pmid_count,
                            row.status,
                            row.resolved,
                            row.landed_at,
                        ]
                        for row in plan.batch_rows
                    ],
                )
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise

        run_rows = connection.execute(
            f"SELECT COUNT(*) FROM {run_table_sql} WHERE run_id = ?",
            [plan.run_id],
        ).fetchone()[0]
        batch_rows = connection.execute(
            f"SELECT COUNT(*) FROM {batch_table_sql} WHERE run_id = ?",
            [plan.run_id],
        ).fetchone()[0]
    finally:
        connection.close()
    return LocalLedgerCounts(run_rows=run_rows, batch_rows=batch_rows)
