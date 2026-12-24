from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence


HASH_CHUNK_SIZE = 1024 * 1024


class BronzeInventoryError(ValueError):
    """Raised when a run manifest cannot describe a safe Bronze inventory."""


@dataclass(frozen=True)
class RunInventoryRecord:
    run_id: str
    configuration_fingerprint: str
    pmid_topics_file: str
    pmid_topics_sha256: str | None
    acquisition_summary_sha256: str | None
    unique_pmids: int
    records_with_abstracts: int
    source_manifest_sha256: str | None


@dataclass(frozen=True)
class BatchInventoryRecord:
    run_id: str
    batch_id: str
    relative_path: str
    sha256: str | None
    bytes: int | None
    requested_pmid_count: int
    returned_pmid_count: int
    missing_pmid_count: int
    status: str
    resolved: bool


@dataclass(frozen=True)
class BronzeInventory:
    run: RunInventoryRecord
    batches: tuple[BatchInventoryRecord, ...]


@dataclass(frozen=True)
class InventoryVerification:
    run_id: str
    batches_inventoried: int
    pmids_covered: int
    total_bytes: int
    checksum_mismatches: tuple[str, ...]
    byte_mismatches: tuple[str, ...]
    missing_files: tuple[str, ...]
    consistency_errors: tuple[str, ...]
    duplicate_pmids: int

    @property
    def passed(self) -> bool:
        return not any(
            (
                self.checksum_mismatches,
                self.byte_mismatches,
                self.missing_files,
                self.consistency_errors,
                self.duplicate_pmids,
            )
        )


def _read_manifest(run_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise BronzeInventoryError(
            f"Cannot read acquisition manifest ({type(error).__name__})."
        ) from error
    if not isinstance(payload, dict):
        raise BronzeInventoryError("Acquisition manifest must be a JSON object.")
    return payload


def _required_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise BronzeInventoryError(f"Manifest field {field!r} must be non-empty text.")
    return value


def _required_count(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise BronzeInventoryError(
            f"Manifest field {field!r} must be a non-negative integer."
        )
    return value


def _safe_run_path(run_dir: Path, relative_path: str) -> Path:
    if not relative_path or Path(relative_path).is_absolute():
        raise BronzeInventoryError("Manifest file paths must be relative to the run.")
    candidate = (run_dir / relative_path).resolve()
    if run_dir.resolve() not in candidate.parents:
        raise BronzeInventoryError("Manifest file path escapes the run directory.")
    return candidate


def _stream_sha256(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    byte_count = 0
    with path.open("rb") as source:
        while chunk := source.read(HASH_CHUNK_SIZE):
            digest.update(chunk)
            byte_count += len(chunk)
    return digest.hexdigest(), byte_count


def _optional_sha256(path: Path) -> tuple[str | None, int | None]:
    if not path.is_file():
        return None, None
    return _stream_sha256(path)


def _manifest_batch_records(
    run_id: str,
    batch_payloads: Any,
) -> tuple[dict[str, Mapping[str, Any]], tuple[Mapping[str, Any], ...]]:
    if not isinstance(batch_payloads, list):
        raise BronzeInventoryError("Manifest batches must be a list.")
    by_id: dict[str, Mapping[str, Any]] = {}
    ordered = []
    for index, batch in enumerate(batch_payloads):
        if not isinstance(batch, dict):
            raise BronzeInventoryError(f"Manifest batch {index} must be an object.")
        batch_id = _required_text(batch.get("batch_id"), "batch_id")
        if batch_id in by_id:
            raise BronzeInventoryError(f"Duplicate batch_id {batch_id!r}.")
        if batch.get("run_id", run_id) != run_id:
            raise BronzeInventoryError(f"Batch {batch_id!r} has a different run_id.")
        by_id[batch_id] = batch
        ordered.append(batch)
    return by_id, tuple(ordered)


def _batch_pmid_lists(
    batch: Mapping[str, Any],
) -> tuple[list[str], list[str], list[str]]:
    pmid_lists = []
    for field in ("requested_pmids", "returned_pmids", "missing_pmids"):
        values = batch.get(field)
        if not isinstance(values, list) or any(
            not isinstance(pmid, str) or not pmid.isdigit() for pmid in values
        ):
            raise BronzeInventoryError(f"Batch {field} must be a list of PMIDs.")
        pmid_lists.append(values)
    return pmid_lists[0], pmid_lists[1], pmid_lists[2]


def _batch_counts(batch: Mapping[str, Any]) -> tuple[int, int, int]:
    requested, returned, missing = _batch_pmid_lists(batch)
    return len(requested), len(returned), len(missing)


def build_inventory(run_dir: Path) -> BronzeInventory:
    """Build typed run and batch inventory records without parsing XML."""
    run_dir = Path(run_dir).resolve()
    if not run_dir.is_dir():
        raise BronzeInventoryError("Run directory does not exist.")

    manifest = _read_manifest(run_dir)
    run_id = _required_text(manifest.get("run_id"), "run_id")
    fingerprint = _required_text(
        manifest.get("configuration_fingerprint"),
        "configuration_fingerprint",
    )
    pmid_topics_file = _required_text(
        manifest.get("pmid_topics_file"),
        "pmid_topics_file",
    )
    counts = manifest.get("counts")
    if not isinstance(counts, dict):
        raise BronzeInventoryError("Manifest counts must be an object.")

    pmid_topics_path = _safe_run_path(run_dir, pmid_topics_file)
    pmid_topics_sha256, _ = _optional_sha256(pmid_topics_path)
    summary_sha256, _ = _optional_sha256(run_dir / "acquisition_summary.md")
    manifest_sha256, _ = _optional_sha256(run_dir / "manifest.json")
    _, ordered_batch_payloads = _manifest_batch_records(
        run_id,
        manifest.get("batches"),
    )

    run_record = RunInventoryRecord(
        run_id=run_id,
        configuration_fingerprint=fingerprint,
        pmid_topics_file=pmid_topics_file,
        pmid_topics_sha256=pmid_topics_sha256,
        acquisition_summary_sha256=summary_sha256,
        unique_pmids=_required_count(counts.get("unique_pmids"), "unique_pmids"),
        records_with_abstracts=_required_count(
            counts.get("records_with_abstracts"),
            "records_with_abstracts",
        ),
        source_manifest_sha256=manifest_sha256,
    )

    batch_records = []
    for batch in ordered_batch_payloads:
        batch_id = _required_text(batch.get("batch_id"), "batch_id")
        relative_path = _required_text(batch.get("file"), "file")
        path = _safe_run_path(run_dir, relative_path)
        checksum, byte_count = _optional_sha256(path)
        requested_count, returned_count, missing_count = _batch_counts(batch)
        status = _required_text(batch.get("status"), "status")
        resolved = batch.get("resolved")
        if not isinstance(resolved, bool):
            raise BronzeInventoryError(
                f"Batch {batch_id!r} resolved field must be a boolean."
            )
        batch_records.append(
            BatchInventoryRecord(
                run_id=run_id,
                batch_id=batch_id,
                relative_path=relative_path,
                sha256=checksum,
                bytes=byte_count,
                requested_pmid_count=requested_count,
                returned_pmid_count=returned_count,
                missing_pmid_count=missing_count,
                status=status,
                resolved=resolved,
            )
        )

    return BronzeInventory(run=run_record, batches=tuple(batch_records))


def _read_topic_map_pmids(path: Path) -> tuple[set[str], int]:
    pmids: set[str] = set()
    duplicate_count = 0
    try:
        with path.open("r", encoding="utf-8") as source:
            for line in source:
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError("JSONL row must be an object.")
                pmid = row.get("pmid")
                topic_keys = row.get("topic_keys")
                if (
                    not isinstance(pmid, str)
                    or not pmid.isdigit()
                    or not isinstance(topic_keys, list)
                    or any(not isinstance(key, str) for key in topic_keys)
                ):
                    raise ValueError("Invalid PMID-topic row.")
                if pmid in pmids:
                    duplicate_count += 1
                pmids.add(pmid)
    except (OSError, json.JSONDecodeError, ValueError) as error:
        raise BronzeInventoryError(
            f"PMID-topic map is unreadable or malformed ({type(error).__name__})."
        ) from error
    return pmids, duplicate_count


def verify_inventory(
    run_dir: Path,
    inventory: BronzeInventory,
) -> InventoryVerification:
    """Recompute checksums and counts from files, without parsing XML."""
    run_dir = Path(run_dir).resolve()
    checksums: list[str] = []
    byte_mismatches: list[str] = []
    missing_files: list[str] = []
    errors: list[str] = []
    duplicate_pmids = 0
    returned_pmids: set[str] = set()
    total_bytes = 0

    try:
        manifest = _read_manifest(run_dir)
        manifest_sha256, _ = _stream_sha256(run_dir / "manifest.json")
    except (BronzeInventoryError, OSError) as error:
        return InventoryVerification(
            run_id=inventory.run.run_id,
            batches_inventoried=len(inventory.batches),
            pmids_covered=0,
            total_bytes=0,
            checksum_mismatches=("manifest.json",),
            byte_mismatches=(),
            missing_files=("manifest.json",),
            consistency_errors=(str(error),),
            duplicate_pmids=0,
        )

    if manifest_sha256 != inventory.run.source_manifest_sha256:
        checksums.append("manifest.json")
    if manifest.get("run_id") != inventory.run.run_id:
        errors.append("Manifest run_id differs from inventory.")
    if manifest.get("configuration_fingerprint") != inventory.run.configuration_fingerprint:
        errors.append("Configuration fingerprint differs from inventory.")

    counts = manifest.get("counts")
    if not isinstance(counts, dict):
        counts = {}
        errors.append("Manifest counts are missing or malformed.")

    pmid_topics_file = inventory.run.pmid_topics_file
    try:
        pmid_topics_file = _required_text(
            manifest.get("pmid_topics_file"),
            "pmid_topics_file",
        )
        pmid_topics_path = _safe_run_path(run_dir, pmid_topics_file)
        actual_map_sha256, _ = _optional_sha256(pmid_topics_path)
        expected_map_sha256 = manifest.get("pmid_topics_sha256")
        if actual_map_sha256 is None:
            missing_files.append(pmid_topics_file)
        elif (
            actual_map_sha256 != expected_map_sha256
            or actual_map_sha256 != inventory.run.pmid_topics_sha256
        ):
            checksums.append(pmid_topics_file)
        if pmid_topics_file != inventory.run.pmid_topics_file:
            errors.append("PMID-topic map filename differs from inventory.")
        map_pmids, duplicate_pmids = _read_topic_map_pmids(pmid_topics_path)
    except BronzeInventoryError as error:
        map_pmids = set()
        errors.append(str(error))

    summary_path = run_dir / "acquisition_summary.md"
    actual_summary_sha256, _ = _optional_sha256(summary_path)
    if actual_summary_sha256 is None:
        missing_files.append("acquisition_summary.md")
    elif actual_summary_sha256 != inventory.run.acquisition_summary_sha256:
        checksums.append("acquisition_summary.md")

    manifest_batches_by_id, ordered_manifest_batches = _manifest_batch_records(
        inventory.run.run_id,
        manifest.get("batches"),
    )
    inventory_batches_by_id: dict[str, BatchInventoryRecord] = {}
    for batch in inventory.batches:
        if batch.batch_id in inventory_batches_by_id:
            errors.append(f"Duplicate inventory batch_id {batch.batch_id!r}.")
        inventory_batches_by_id[batch.batch_id] = batch
    if set(manifest_batches_by_id) != set(inventory_batches_by_id):
        errors.append("Manifest and inventory batch IDs differ.")

    for manifest_batch in ordered_manifest_batches:
        batch_id = manifest_batch["batch_id"]
        inventory_batch = inventory_batches_by_id.get(batch_id)
        if inventory_batch is None:
            errors.append(f"Batch {batch_id!r} is missing from inventory.")
            continue

        relative_path = _required_text(manifest_batch.get("file"), "file")
        if relative_path != inventory_batch.relative_path:
            errors.append(f"Batch {batch_id!r} path differs from inventory.")
        try:
            path = _safe_run_path(run_dir, relative_path)
        except BronzeInventoryError as error:
            errors.append(f"Batch {batch_id!r}: {error}")
            continue

        if not path.is_file():
            missing_files.append(relative_path)
            continue
        actual_sha256, actual_bytes = _stream_sha256(path)
        total_bytes += actual_bytes
        if (
            actual_sha256 != manifest_batch.get("sha256")
            or actual_sha256 != inventory_batch.sha256
        ):
            checksums.append(relative_path)
        if (
            actual_bytes != manifest_batch.get("bytes")
            or actual_bytes != inventory_batch.bytes
        ):
            byte_mismatches.append(relative_path)

        requested_count, returned_count, missing_count = _batch_counts(manifest_batch)
        expected_inventory_values = (
            inventory_batch.run_id == inventory.run.run_id,
            inventory_batch.requested_pmid_count == requested_count,
            inventory_batch.returned_pmid_count == returned_count,
            inventory_batch.missing_pmid_count == missing_count,
            inventory_batch.status == manifest_batch.get("status"),
            inventory_batch.resolved == manifest_batch.get("resolved"),
        )
        if not all(expected_inventory_values):
            errors.append(f"Batch {batch_id!r} metadata differs from manifest.")

        if manifest_batch.get("record_count") != returned_count:
            errors.append(f"Batch {batch_id!r} record count differs from returned count.")

        try:
            requested, returned, missing = _batch_pmid_lists(manifest_batch)
        except BronzeInventoryError as error:
            errors.append(f"Batch {batch_id!r}: {error}")
            continue
        if len(set(requested)) != len(requested):
            errors.append(f"Batch {batch_id!r} contains duplicate requested PMIDs.")
        if len(set(returned)) != len(returned):
            duplicate_pmids += len(returned) - len(set(returned))
        if len(set(missing)) != len(missing):
            errors.append(f"Batch {batch_id!r} contains duplicate missing PMIDs.")
        if not set(missing).issubset(requested):
            errors.append(f"Batch {batch_id!r} has missing PMIDs not requested.")
        if set(returned).intersection(missing):
            errors.append(f"Batch {batch_id!r} marks PMIDs both returned and missing.")
        duplicate_pmids += sum(pmid in returned_pmids for pmid in set(returned))
        returned_pmids.update(returned)

        if manifest_batch.get("status") != "completed" or not manifest_batch.get(
            "resolved"
        ):
            errors.append(f"Batch {batch_id!r} is not completed and resolved.")

    if len(ordered_manifest_batches) != len(inventory.batches):
        errors.append("Batch count differs between manifest and inventory.")
    expected_files = {
        "manifest.json",
        "acquisition_summary.md",
        pmid_topics_file,
        *(batch["file"] for batch in ordered_manifest_batches),
    }
    try:
        actual_files = {
            path.relative_to(run_dir).as_posix()
            for path in run_dir.rglob("*")
            if path.is_file()
        }
        missing_files.extend(sorted(expected_files - actual_files))
        unexpected_files = sorted(actual_files - expected_files)
        if unexpected_files:
            errors.append(
                "Unexpected files in immutable run folder: "
                + ", ".join(unexpected_files)
            )
    except OSError as error:
        errors.append(f"Cannot enumerate run files ({type(error).__name__}).")

    try:
        declared_unique_pmids = _required_count(
            counts.get("unique_pmids"),
            "unique_pmids",
        )
        declared_fetched = _required_count(
            counts.get("records_fetched"),
            "records_fetched",
        )
        _required_count(
            counts.get("records_with_abstracts"),
            "records_with_abstracts",
        )
    except BronzeInventoryError as error:
        errors.append(str(error))
        declared_unique_pmids = -1
        declared_fetched = -1
    if inventory.run.unique_pmids != declared_unique_pmids:
        errors.append("Unique PMID count differs from manifest.")
    if inventory.run.records_with_abstracts != counts.get("records_with_abstracts"):
        errors.append("Abstract-bearing record count differs from manifest.")
    if len(returned_pmids) != declared_unique_pmids or declared_fetched != len(
        returned_pmids
    ):
        errors.append("Unique returned PMID count differs from run counts.")
    if len(map_pmids) != declared_unique_pmids:
        errors.append("PMID-topic map row count differs from run counts.")
    if map_pmids != returned_pmids:
        errors.append("PMID-topic map does not match the batch returned PMID set.")
    if manifest.get("status") != "completed":
        errors.append("Acquisition run is not completed.")

    return InventoryVerification(
        run_id=inventory.run.run_id,
        batches_inventoried=len(inventory.batches),
        pmids_covered=len(returned_pmids),
        total_bytes=total_bytes,
        checksum_mismatches=tuple(sorted(set(checksums))),
        byte_mismatches=tuple(sorted(set(byte_mismatches))),
        missing_files=tuple(sorted(set(missing_files))),
        consistency_errors=tuple(errors),
        duplicate_pmids=duplicate_pmids,
    )


def assert_existing_run_is_identical(
    destination_run_dir: Path,
    expected_inventory: BronzeInventory,
) -> None:
    """Reject reuse of an existing destination unless every checksum matches."""
    destination_run_dir = Path(destination_run_dir)
    if not destination_run_dir.exists():
        return
    result = verify_inventory(destination_run_dir, expected_inventory)
    if not result.passed:
        raise BronzeInventoryError(
            "Refusing to write into an existing run folder because its contents "
            "are not checksum-identical to the expected inventory."
        )


def _verification_summary(
    inventory: BronzeInventory,
    verification: InventoryVerification,
) -> dict[str, Any]:
    return {
        "run_id": inventory.run.run_id,
        "verification_passed": verification.passed,
        "batches_inventoried": verification.batches_inventoried,
        "pmids_covered": verification.pmids_covered,
        "checksum_mismatch_count": len(verification.checksum_mismatches),
        "checksum_mismatches": list(verification.checksum_mismatches),
        "byte_mismatch_count": len(verification.byte_mismatches),
        "missing_files": list(verification.missing_files),
        "duplicate_pmids": verification.duplicate_pmids,
        "total_bytes": verification.total_bytes,
        "consistency_errors": list(verification.consistency_errors),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inventory and verify an immutable PubMed Bronze run."
    )
    parser.add_argument("run_dir", type=Path, help="Local acquisition run directory.")
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Recompute checksums and counts against files in the run directory.",
    )
    args = parser.parse_args(argv)

    try:
        inventory = build_inventory(args.run_dir)
        if args.verify:
            verification = verify_inventory(args.run_dir, inventory)
            print(
                json.dumps(
                    _verification_summary(inventory, verification),
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0 if verification.passed else 1
        print(
            json.dumps(
                {
                    "run": asdict(inventory.run),
                    "batches": [asdict(batch) for batch in inventory.batches],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    except BronzeInventoryError as error:
        parser.exit(2, f"Inventory error: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
