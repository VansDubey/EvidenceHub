from __future__ import annotations

import argparse
import json
import os
import tempfile
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Sequence

from data_engineering.pubmed.xml_inspection import (
    XMLInspectionError,
    inspect_efetch_xml,
)

from .inventory import (
    BatchInventoryRecord,
    BronzeInventory,
    BronzeInventoryError,
    InventoryVerification,
    _stream_sha256,
    build_inventory,
    verify_inventory,
)


BatchValidationStatus = Literal["valid", "quarantined"]
RunValidationStatus = Literal["passed", "failed"]
DEFAULT_REPORT_ROOT = (
    Path(__file__).resolve().parents[3] / "data" / "reports" / "bronze_validation"
)


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    message: str


@dataclass(frozen=True)
class BatchValidationResult:
    batch_id: str
    relative_path: str
    status: BatchValidationStatus
    xml_record_count: int | None
    issues: tuple[ValidationIssue, ...]


@dataclass(frozen=True)
class BronzeValidationReport:
    run_id: str | None
    validated_at_utc: datetime
    batches: tuple[BatchValidationResult, ...]
    run_issues: tuple[ValidationIssue, ...]

    @property
    def status(self) -> RunValidationStatus:
        return (
            "passed"
            if not self.run_issues
            and all(batch.status == "valid" for batch in self.batches)
            else "failed"
        )


def _issue(code: str, message: str) -> ValidationIssue:
    return ValidationIssue(code=code, message=message)


def _batch_for_consistency_error(
    message: str,
    batches: tuple[BatchInventoryRecord, ...],
) -> BatchInventoryRecord | None:
    return next(
        (batch for batch in batches if f"Batch {batch.batch_id!r}" in message),
        None,
    )


def _safe_batch_path(run_dir: Path, relative_path: str) -> Path:
    if not relative_path or Path(relative_path).is_absolute():
        raise BronzeInventoryError("Manifest batch paths must be relative to the run.")
    batch_path = (run_dir / relative_path).resolve()
    if run_dir not in batch_path.parents:
        raise BronzeInventoryError("Manifest batch path escapes the run directory.")
    return batch_path


def _returned_pmids_by_batch(run_dir: Path) -> dict[str, set[str]]:
    try:
        manifest = json.loads(
            (run_dir / "manifest.json").read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError) as error:
        raise BronzeInventoryError(
            f"Cannot read manifest PMID lists ({type(error).__name__})."
        ) from error
    batches = manifest.get("batches") if isinstance(manifest, dict) else None
    if not isinstance(batches, list):
        raise BronzeInventoryError("Manifest batches must be a list.")

    returned_pmids = {}
    for batch in batches:
        if not isinstance(batch, dict):
            raise BronzeInventoryError("Manifest batch must be an object.")
        batch_id = batch.get("batch_id")
        pmids = batch.get("returned_pmids")
        if (
            not isinstance(batch_id, str)
            or not batch_id
            or not isinstance(pmids, list)
            or any(not isinstance(pmid, str) or not pmid.isdigit() for pmid in pmids)
            or batch_id in returned_pmids
        ):
            raise BronzeInventoryError("Manifest returned PMID list is invalid.")
        returned_pmids[batch_id] = set(pmids)
    return returned_pmids


def _inventory_issues(
    verification: InventoryVerification,
    inventory: BronzeInventory,
) -> tuple[dict[str, list[ValidationIssue]], list[ValidationIssue]]:
    batch_issues = {batch.batch_id: [] for batch in inventory.batches}
    run_issues: list[ValidationIssue] = []
    batches_by_path = {
        batch.relative_path: batch for batch in inventory.batches
    }

    for path in verification.missing_files:
        batch = batches_by_path.get(path)
        if batch is None:
            run_issues.append(_issue("missing_run_file", f"Missing file: {path}"))
        else:
            batch_issues[batch.batch_id].append(
                _issue("missing_file", f"Missing source batch: {path}")
            )
    for path in verification.checksum_mismatches:
        batch = batches_by_path.get(path)
        if batch is None:
            run_issues.append(
                _issue("checksum_mismatch", f"Checksum mismatch: {path}")
            )
        else:
            batch_issues[batch.batch_id].append(
                _issue("checksum_mismatch", f"Checksum mismatch: {path}")
            )
    for path in verification.byte_mismatches:
        batch = batches_by_path.get(path)
        if batch is None:
            run_issues.append(
                _issue("byte_count_mismatch", f"Byte count mismatch: {path}")
            )
        else:
            batch_issues[batch.batch_id].append(
                _issue("byte_count_mismatch", f"Byte count mismatch: {path}")
            )

    for message in verification.consistency_errors:
        if message.startswith("Unexpected files in immutable run folder: "):
            extra_paths = message.split(": ", 1)[1].split(", ")
            run_issues.extend(
                _issue("unexpected_file", f"Unexpected file in Bronze run: {path}")
                for path in extra_paths
            )
            continue
        batch = _batch_for_consistency_error(message, inventory.batches)
        if batch is None:
            run_issues.append(_issue("inventory_inconsistent", message))
        else:
            batch_issues[batch.batch_id].append(
                _issue("batch_inconsistent", message)
            )
    if verification.duplicate_pmids:
        run_issues.append(
            _issue(
                "duplicate_pmids",
                f"Inventory contains {verification.duplicate_pmids} duplicate PMID occurrence(s).",
            )
        )

    return batch_issues, run_issues


def _validation_report(
    run_id: str | None,
    batches: tuple[BatchValidationResult, ...] = (),
    run_issues: tuple[ValidationIssue, ...] = (),
) -> BronzeValidationReport:
    return BronzeValidationReport(
        run_id=run_id,
        validated_at_utc=datetime.now(timezone.utc),
        batches=batches,
        run_issues=run_issues,
    )


def _verify_selected_batches(
    run_dir: Path,
    selected_batches: tuple[BatchInventoryRecord, ...],
) -> tuple[dict[str, list[ValidationIssue]], list[ValidationIssue]]:
    """Verify file existence, byte count, and SHA-256 for selected batches only."""
    batch_issues: dict[str, list[ValidationIssue]] = {
        batch.batch_id: [] for batch in selected_batches
    }
    run_issues: list[ValidationIssue] = []
    for batch in selected_batches:
        try:
            path = _safe_batch_path(run_dir, batch.relative_path)
        except BronzeInventoryError as error:
            batch_issues[batch.batch_id].append(_issue("batch_inconsistent", str(error)))
            continue
        if not path.is_file():
            batch_issues[batch.batch_id].append(
                _issue("missing_file", f"Missing source batch: {batch.relative_path}")
            )
            continue
        actual_sha256, actual_bytes = _stream_sha256(path)
        if actual_sha256 != batch.sha256:
            batch_issues[batch.batch_id].append(
                _issue("checksum_mismatch", f"Checksum mismatch: {batch.relative_path}")
            )
        if actual_bytes != batch.bytes:
            batch_issues[batch.batch_id].append(
                _issue("byte_count_mismatch", f"Byte count mismatch: {batch.relative_path}")
            )
    return batch_issues, run_issues


def validate_bronze_run(
    run_dir: Path,
    inventory: BronzeInventory | None = None,
    *,
    limit_batches: int | None = None,
) -> BronzeValidationReport:
    """Validate inventory integrity and PubMed XML without changing raw inputs.

    When limit_batches is provided, only the first limit_batches batches are
    checksummed and XML-validated (partial validation for pilot runs).
    """
    run_dir = Path(run_dir).resolve()
    if limit_batches is not None and limit_batches < 1:
        raise ValueError("limit_batches must be positive.")
    if inventory is None:
        try:
            inventory = build_inventory(run_dir)
        except (BronzeInventoryError, OSError) as error:
            return _validation_report(
                None,
                run_issues=(
                    _issue(
                        "inventory_unavailable",
                        f"Cannot build Bronze inventory ({type(error).__name__}): {error}",
                    ),
                ),
            )

    selected_batches = (
        inventory.batches[:limit_batches]
        if limit_batches is not None
        else inventory.batches
    )

    if limit_batches is None:
        try:
            verification = verify_inventory(run_dir, inventory)
        except (BronzeInventoryError, OSError) as error:
            issue = _issue(
                "inventory_unreadable",
                f"Cannot verify Bronze inventory ({type(error).__name__}): {error}",
            )
            return _validation_report(
                inventory.run.run_id,
                batches=tuple(
                    BatchValidationResult(
                        batch_id=batch.batch_id,
                        relative_path=batch.relative_path,
                        status="quarantined",
                        xml_record_count=None,
                        issues=(issue,),
                    )
                    for batch in selected_batches
                ),
                run_issues=(issue,),
            )
        batch_issues, run_issues = _inventory_issues(verification, inventory)
    else:
        batch_issues, run_issues = _verify_selected_batches(run_dir, selected_batches)

    try:
        returned_pmids = _returned_pmids_by_batch(run_dir)
        if set(returned_pmids) != {batch.batch_id for batch in inventory.batches}:
            raise BronzeInventoryError(
                "Manifest returned PMID batch IDs differ from inventory."
            )
    except BronzeInventoryError as error:
        returned_pmids = {}
        run_issues.append(_issue("inventory_inconsistent", str(error)))

    batch_results = []
    for batch in selected_batches:
        issues = list(batch_issues[batch.batch_id])
        xml_record_count = None
        if run_issues:
            issues.append(
                _issue(
                    "run_not_eligible",
                    "Run-level validation failed; this batch is not eligible for processing.",
                )
            )
        if not issues:
            try:
                batch_path = _safe_batch_path(run_dir, batch.relative_path)
            except BronzeInventoryError as error:
                issues.append(_issue("batch_inconsistent", str(error)))
            else:
                try:
                    raw_xml = batch_path.read_bytes()
                except OSError as error:
                    issues.append(
                        _issue(
                            "unreadable_file",
                            f"Cannot read source batch ({type(error).__name__}).",
                        )
                    )
                else:
                    try:
                        inspection = inspect_efetch_xml(raw_xml)
                    except XMLInspectionError as error:
                        issues.append(_issue("invalid_pubmed_xml", str(error)))
                    else:
                        xml_record_count = inspection.record_count
                        if xml_record_count != batch.returned_pmid_count:
                            issues.append(
                                _issue(
                                    "record_count_mismatch",
                                    "XML record count differs from the manifest returned PMID count.",
                                )
                            )
                        actual_pmids = {
                            record.pmid for record in inspection.records
                        }
                        expected_pmids = returned_pmids.get(batch.batch_id)
                        if (
                            expected_pmids is not None
                            and actual_pmids != expected_pmids
                        ):
                            issues.append(
                                _issue(
                                    "pmid_set_mismatch",
                                    "XML PMID set differs from the manifest returned PMID set.",
                                )
                            )
                        pmid_counts = Counter(
                            record.pmid for record in inspection.records
                        )
                        duplicate_count = sum(
                            count - 1
                            for count in pmid_counts.values()
                            if count > 1
                        )
                        if duplicate_count:
                            issues.append(
                                _issue(
                                    "duplicate_pmids",
                                    f"XML contains {duplicate_count} duplicate PMID occurrence(s).",
                                )
                            )

        batch_results.append(
            BatchValidationResult(
                batch_id=batch.batch_id,
                relative_path=batch.relative_path,
                status="quarantined" if issues else "valid",
                xml_record_count=xml_record_count,
                issues=tuple(issues),
            )
        )

    return _validation_report(
        inventory.run.run_id,
        batches=tuple(batch_results),
        run_issues=tuple(run_issues),
    )


def _report_directory_name(run_id: str | None) -> str:
    if (
        run_id
        and run_id not in {".", ".."}
        and "/" not in run_id
        and "\\" not in run_id
        and ":" not in run_id
    ):
        return run_id
    return "_unknown_run"


def write_validation_report(
    report: BronzeValidationReport,
    report_root: Path = DEFAULT_REPORT_ROOT,
) -> Path:
    """Atomically write a report outside the immutable raw run directory."""
    report_directory = Path(report_root) / _report_directory_name(report.run_id)
    report_directory.mkdir(parents=True, exist_ok=True)
    timestamp = report.validated_at_utc.strftime("%Y%m%dT%H%M%S%fZ")
    destination = report_directory / f"validation_{timestamp}.json"
    payload = {
        "schema_version": 1,
        "run_id": report.run_id,
        "status": report.status,
        "validated_at_utc": report.validated_at_utc.isoformat().replace(
            "+00:00",
            "Z",
        ),
        "run_issues": [asdict(issue) for issue in report.run_issues],
        "batches": [
            {
                **asdict(batch),
                "issues": [asdict(issue) for issue in batch.issues],
            }
            for batch in report.batches
        ],
    }
    encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=report_directory,
            prefix=f".{destination.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            temporary_file.write(encoded)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, destination)
        temporary_path = None
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return destination


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a PubMed Bronze run and write a separate report."
    )
    parser.add_argument("run_dir", type=Path, help="Local acquisition run directory.")
    parser.add_argument(
        "--report-root",
        type=Path,
        default=DEFAULT_REPORT_ROOT,
        help=f"Report directory outside the raw run (default: {DEFAULT_REPORT_ROOT}).",
    )
    args = parser.parse_args(argv)

    report = validate_bronze_run(args.run_dir)
    report_path = write_validation_report(report, args.report_root)
    print(
        json.dumps(
            {
                "run_id": report.run_id,
                "status": report.status,
                "batches_validated": len(report.batches),
                "batches_quarantined": sum(
                    batch.status == "quarantined" for batch in report.batches
                ),
                "report_path": str(report_path),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0 if report.status == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
