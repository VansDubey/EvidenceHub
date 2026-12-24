from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Sequence

from .client import (
    MAX_ESEARCH_RETMAX,
    NCBIClient,
    NCBIConfig,
    NCBIError,
)
from .topics import PUBMED_TOPICS, PubMedTopic
from .xml_inspection import EFetchInspection, PubMedRecordInspection, inspect_efetch_xml


MANIFEST_VERSION = 1
PUBMED_UID_RETRIEVAL_LIMIT = 10_000
EDAT_START = date(1800, 1, 1)
EDAT_END = date(3000, 12, 31)
DEFAULT_SEARCH_PAGE_SIZE = MAX_ESEARCH_RETMAX
logger = logging.getLogger(__name__)


class AcquisitionError(RuntimeError):
    """Raised when an acquisition run cannot be safely resumed or written."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_replace(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".part",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            temporary_file.write(data)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        for attempt in range(5):
            try:
                os.replace(temporary_path, path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.1 * (2**attempt))
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _atomic_create(path: Path, data: bytes) -> None:
    """Atomically publish a new file without replacing an existing raw file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".part",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            temporary_file.write(data)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.link(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _write_manifest(run_dir: Path, manifest: dict[str, Any]) -> None:
    manifest["updated_at"] = _utc_now()
    encoded = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _atomic_replace(run_dir / "manifest.json", encoded)


def _configuration_fingerprint(
    topics: Sequence[PubMedTopic],
    *,
    search_page_size: int,
    efetch_batch_size: int,
    max_uids_per_window: int,
) -> str:
    payload = {
        "manifest_version": MANIFEST_VERSION,
        "topics": [
            {"key": topic.key, "label": topic.label, "query": topic.query}
            for topic in topics
        ],
        "search_page_size": search_page_size,
        "efetch_batch_size": efetch_batch_size,
        "max_uids_per_window": max_uids_per_window,
        "partition_strategy": "recursive-edat-windows-v1",
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return _sha256(canonical)


def _new_manifest(
    run_id: str,
    fingerprint: str,
    topics: Sequence[PubMedTopic],
    *,
    search_page_size: int,
    efetch_batch_size: int,
    max_uids_per_window: int,
) -> dict[str, Any]:
    return {
        "manifest_version": MANIFEST_VERSION,
        "run_id": run_id,
        "configuration_fingerprint": fingerprint,
        "status": "planned",
        "started_at": _utc_now(),
        "updated_at": _utc_now(),
        "completed_at": None,
        "configuration": {
            "search_page_size": search_page_size,
            "efetch_batch_size": efetch_batch_size,
            "max_uids_per_window": max_uids_per_window,
            "partition_strategy": "recursive-edat-windows-v1",
        },
        "topics": {
            topic.key: {
                "label": topic.label,
                "query": topic.query,
                "status": "planned",
                "reported_count": None,
                "retrieved_unique_pmids": 0,
                "windows": [],
            }
            for topic in topics
        },
        "pmid_topics_file": "pmid_topics.jsonl",
        "pmid_topics_sha256": None,
        "batches": [],
        "counts": {
            "unique_pmids": 0,
            "records_fetched": 0,
            "records_with_abstracts": 0,
            "records_without_abstracts": 0,
            "records_without_publication_dates": 0,
        },
        "errors": [],
    }


def _open_run(
    output_root: Path,
    fingerprint: str,
    topics: Sequence[PubMedTopic],
    *,
    search_page_size: int,
    efetch_batch_size: int,
    max_uids_per_window: int,
    new_run: bool,
) -> tuple[Path, dict[str, Any], bool]:
    runs_dir = output_root / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    matching_runs: list[tuple[Path, dict[str, Any]]] = []
    existing_manifest_found = False

    for candidate in sorted(runs_dir.iterdir()):
        manifest_path = candidate / "manifest.json"
        if not candidate.is_dir() or not manifest_path.exists():
            continue
        existing_manifest_found = True
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise AcquisitionError(
                f"Cannot safely inspect existing manifest {manifest_path.name}: "
                f"{type(error).__name__}."
            ) from error
        if manifest.get("configuration_fingerprint") == fingerprint:
            matching_runs.append((candidate, manifest))

    if not new_run and matching_runs:
        return matching_runs[-1][0], matching_runs[-1][1], True
    if not new_run and existing_manifest_found:
        raise AcquisitionError(
            "Existing acquisition runs use a different configuration. "
            "Use --new-run to create a fresh snapshot."
        )

    run_prefix = (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        + "_"
        + fingerprint[:10]
    )
    run_id = run_prefix
    suffix = 1
    while (runs_dir / run_id).exists():
        run_id = f"{run_prefix}_{suffix}"
        suffix += 1

    run_dir = runs_dir / run_id
    run_dir.mkdir()
    manifest = _new_manifest(
        run_id,
        fingerprint,
        topics,
        search_page_size=search_page_size,
        efetch_batch_size=efetch_batch_size,
        max_uids_per_window=max_uids_per_window,
    )
    _write_manifest(run_dir, manifest)
    return run_dir, manifest, False


def _append_error(
    manifest: dict[str, Any],
    *,
    stage: str,
    message: str,
    topic_key: str | None = None,
    batch_id: str | None = None,
) -> None:
    entry: dict[str, Any] = {
        "timestamp": _utc_now(),
        "stage": stage,
        "message": message[:500],
    }
    if topic_key is not None:
        entry["topic_key"] = topic_key
    if batch_id is not None:
        entry["batch_id"] = batch_id
    manifest["errors"].append(entry)


def _window_query(query: str, start: date, end: date) -> str:
    start_text = start.strftime("%Y/%m/%d")
    end_text = end.strftime("%Y/%m/%d")
    return f'({query}) AND ({start_text}[EDAT] : {end_text}[EDAT])'


def _retrieve_window_pages(
    client: NCBIClient,
    *,
    query: str,
    expected_count: int,
    window: dict[str, Any],
    topic_key: str,
    topic_pmids: set[str],
    pmid_topics: dict[str, set[str]],
    search_page_size: int,
    save: Any,
) -> bool:
    window["status"] = "in_progress"
    window["reported_count"] = expected_count
    window["pages"] = []
    window["retrieved_unique_pmids"] = 0
    save()

    window_ids: set[str] = set()
    retstart = 0
    while retstart < expected_count:
        requested = min(search_page_size, expected_count - retstart)
        page = {
            "retstart": retstart,
            "retmax": requested,
            "status": "planned",
            "returned_pmids": 0,
        }
        window["pages"].append(page)
        page["status"] = "in_progress"
        save()
        try:
            result = client.esearch(query, retmax=requested, retstart=retstart)
            if result.count != expected_count:
                raise AcquisitionError(
                    "Search count changed while paging this window."
                )
            if not result.pmids:
                raise AcquisitionError(
                    "ESearch returned an empty page before the window was complete."
                )
            if len(result.pmids) < requested and retstart + len(result.pmids) < expected_count:
                raise AcquisitionError(
                    "ESearch returned a short page before the window was complete."
                )

            page["returned_pmids"] = len(result.pmids)
            for pmid in result.pmids:
                if pmid in window_ids:
                    page["status"] = "partial"
                    page["error"] = "A PMID repeated within one search window."
                window_ids.add(pmid)
                topic_pmids.add(pmid)
                pmid_topics.setdefault(pmid, set()).add(topic_key)
            if page["status"] != "partial":
                page["status"] = "completed"
            retstart += len(result.pmids)
            window["retrieved_unique_pmids"] = len(window_ids)
            save()
        except (NCBIError, AcquisitionError) as error:
            page["status"] = "failed"
            page["error"] = str(error)[:500]
            save()
            window["status"] = "partial"
            window["error"] = str(error)[:500]
            save()
            return False

    complete = len(window_ids) == expected_count and all(
        page["status"] == "completed" for page in window["pages"]
    )
    window["status"] = "completed" if complete else "partial"
    if not complete:
        window["error"] = (
            f"Expected {expected_count} unique PMIDs; retrieved {len(window_ids)}."
        )
    save()
    return complete


def _search_edat_window(
    client: NCBIClient,
    *,
    topic: PubMedTopic,
    topic_state: dict[str, Any],
    topic_pmids: set[str],
    pmid_topics: dict[str, set[str]],
    start: date,
    end: date,
    max_uids_per_window: int,
    search_page_size: int,
    save: Any,
    parent: dict[str, Any] | None = None,
) -> tuple[int, bool]:
    query = _window_query(topic.query, start, end)
    window_id = f"edat-{start.isoformat()}-{end.isoformat()}"
    window: dict[str, Any] = {
        "window_id": window_id,
        "edat_start": start.isoformat(),
        "edat_end": end.isoformat(),
        "status": "planned",
        "reported_count": None,
        "retrieved_unique_pmids": 0,
        "pages": [],
        "children": [],
    }
    if parent is None:
        topic_state["windows"].append(window)
    else:
        parent["children"].append(window)
    window["status"] = "in_progress"
    save()

    try:
        count = client.esearch(query, retmax=0).count
    except NCBIError as error:
        window["status"] = "failed"
        window["error"] = str(error)[:500]
        save()
        return 0, False
    window["reported_count"] = count
    save()

    if count <= max_uids_per_window:
        complete = _retrieve_window_pages(
            client,
            query=query,
            expected_count=count,
            window=window,
            topic_key=topic.key,
            topic_pmids=topic_pmids,
            pmid_topics=pmid_topics,
            search_page_size=search_page_size,
            save=save,
        )
        return count, complete

    if start >= end:
        window["status"] = "failed"
        window["error"] = (
            "A single Entry Date day exceeds the PubMed UID retrieval limit."
        )
        save()
        return count, False

    middle = start + (end - start) // 2
    left_count, left_complete = _search_edat_window(
        client,
        topic=topic,
        topic_state=topic_state,
        topic_pmids=topic_pmids,
        pmid_topics=pmid_topics,
        start=start,
        end=middle,
        max_uids_per_window=max_uids_per_window,
        search_page_size=search_page_size,
        save=save,
        parent=window,
    )
    right_count, right_complete = _search_edat_window(
        client,
        topic=topic,
        topic_state=topic_state,
        topic_pmids=topic_pmids,
        pmid_topics=pmid_topics,
        start=middle + timedelta(days=1),
        end=end,
        max_uids_per_window=max_uids_per_window,
        search_page_size=search_page_size,
        save=save,
        parent=window,
    )
    count_reconciles = left_count + right_count == count
    complete = left_complete and right_complete and count_reconciles
    window["status"] = "completed" if complete else "partial"
    if not count_reconciles:
        window["error"] = (
            f"Child window counts total {left_count + right_count}; "
            f"parent count was {count}."
        )
    save()
    return count, complete


def _search_topic(
    client: NCBIClient,
    *,
    topic: PubMedTopic,
    topic_state: dict[str, Any],
    pmid_topics: dict[str, set[str]],
    search_page_size: int,
    max_uids_per_window: int,
    save: Any,
) -> None:
    topic_state.update(
        {
            "status": "in_progress",
            "reported_count": None,
            "retrieved_unique_pmids": 0,
            "windows": [],
        }
    )
    save()
    topic_pmids: set[str] = set()

    try:
        total_count = client.esearch(topic.query, retmax=0).count
        topic_state["reported_count"] = total_count
        save()

        if total_count <= max_uids_per_window:
            window: dict[str, Any] = {
                "window_id": "unpartitioned",
                "status": "planned",
                "reported_count": total_count,
                "retrieved_unique_pmids": 0,
                "pages": [],
                "children": [],
            }
            topic_state["windows"].append(window)
            complete = _retrieve_window_pages(
                client,
                query=topic.query,
                expected_count=total_count,
                window=window,
                topic_key=topic.key,
                topic_pmids=topic_pmids,
                pmid_topics=pmid_topics,
                search_page_size=search_page_size,
                save=save,
            )
        else:
            window_count, complete = _search_edat_window(
                client,
                topic=topic,
                topic_state=topic_state,
                topic_pmids=topic_pmids,
                pmid_topics=pmid_topics,
                start=EDAT_START,
                end=EDAT_END,
                max_uids_per_window=max_uids_per_window,
                search_page_size=search_page_size,
                save=save,
            )
            if window_count != total_count:
                complete = False
                topic_state["error"] = (
                    f"EDAT windows report {window_count} results; "
                    f"unpartitioned query reports {total_count}."
                )

        topic_state["retrieved_unique_pmids"] = len(topic_pmids)
        topic_state["status"] = (
            "completed"
            if complete and len(topic_pmids) == total_count
            else "partial"
        )
        if topic_state["status"] != "completed" and "error" not in topic_state:
            topic_state["error"] = (
                f"Expected {total_count} unique PMIDs; retrieved "
                f"{len(topic_pmids)}."
            )
        save()
    except NCBIError as error:
        topic_state["status"] = "failed"
        topic_state["error"] = str(error)[:500]
        save()


def _write_pmid_topics(
    run_dir: Path,
    pmid_topics: dict[str, set[str]],
) -> str:
    path = run_dir / "pmid_topics.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    digest = hashlib.sha256()
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".part",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            for pmid in sorted(pmid_topics, key=int):
                row = {
                    "pmid": pmid,
                    "topic_keys": sorted(pmid_topics[pmid]),
                }
                encoded = (
                    json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n"
                ).encode("utf-8")
                temporary_file.write(encoded)
                digest.update(encoded)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return digest.hexdigest()


def _read_pmid_topics(path: Path, expected_sha256: str | None) -> dict[str, set[str]]:
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise AcquisitionError("PMID-topic map is missing or unreadable.") from error
    if expected_sha256 is None or _sha256(raw) != expected_sha256:
        raise AcquisitionError("PMID-topic map checksum does not match the manifest.")

    mapping: dict[str, set[str]] = {}
    try:
        for line in raw.splitlines():
            row = json.loads(line)
            pmid = row["pmid"]
            topic_keys = row["topic_keys"]
            if (
                not isinstance(pmid, str)
                or not pmid.isdigit()
                or not isinstance(topic_keys, list)
                or any(not isinstance(key, str) for key in topic_keys)
                or pmid in mapping
            ):
                raise ValueError("Invalid PMID-topic row.")
            mapping[pmid] = set(topic_keys)
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        raise AcquisitionError("PMID-topic map is malformed.") from error
    return mapping


def _batch_path(run_dir: Path, relative_path: str) -> Path:
    candidate = (run_dir / relative_path).resolve()
    if run_dir.resolve() not in candidate.parents:
        raise AcquisitionError("Manifest contains a batch path outside the run folder.")
    return candidate


def _verify_batches(
    run_dir: Path,
    manifest: dict[str, Any],
    save: Any,
) -> tuple[set[str], dict[str, PubMedRecordInspection], bool]:
    covered_pmids: set[str] = set()
    records: dict[str, PubMedRecordInspection] = {}
    all_valid = True

    for batch in manifest["batches"]:
        if batch.get("status") == "planned":
            batch["status"] = "failed"
            batch["error"] = "Run ended before this batch was attempted."
            batch["resolved"] = False
            all_valid = False
            save()
            continue

        relative_path = batch.get("file")
        if not relative_path:
            if batch.get("status") in {"completed", "partial", "in_progress"}:
                batch["status"] = "failed"
                batch["error"] = "Batch has no recorded raw XML path."
                batch["resolved"] = False
                all_valid = False
                save()
            continue

        try:
            path = _batch_path(run_dir, relative_path)
            raw_xml = path.read_bytes()
            checksum = _sha256(raw_xml)
            expected_checksum = batch.get("sha256")
            inspection = inspect_efetch_xml(raw_xml)
            returned_pmids = [record.pmid for record in inspection.records]
            if expected_checksum is not None and checksum != expected_checksum:
                raise AcquisitionError("Saved XML checksum differs from manifest.")
            if (
                batch.get("returned_pmids") is not None
                and returned_pmids != batch["returned_pmids"]
            ):
                raise AcquisitionError(
                    "PMIDs in saved XML differ from manifest."
                )
            if expected_checksum is None:
                batch["sha256"] = checksum
                batch["bytes"] = len(raw_xml)
                batch["returned_pmids"] = returned_pmids
                batch["status"] = (
                    "completed"
                    if set(returned_pmids) == set(batch["requested_pmids"])
                    and len(returned_pmids) == len(set(returned_pmids))
                    else "partial"
                )

            requested = set(batch["requested_pmids"])
            unexpected = set(returned_pmids) - requested
            batch["unexpected_pmids"] = sorted(unexpected, key=int)
            for record in inspection.records:
                if record.pmid in requested:
                    covered_pmids.add(record.pmid)
                    records[record.pmid] = record
            batch["resolved"] = (
                requested.issubset(covered_pmids) and not unexpected
            )
            batch.pop("verification_error", None)
        except (OSError, AcquisitionError, ValueError) as error:
            batch["status"] = "failed"
            batch["verification_error"] = str(error)[:500]
            batch["resolved"] = False
            all_valid = False
        save()

    return covered_pmids, records, all_valid


def _next_batch_id(manifest: dict[str, Any]) -> int:
    ids = []
    for batch in manifest["batches"]:
        try:
            ids.append(int(batch["batch_id"].rsplit("_", 1)[1]))
        except (KeyError, ValueError, IndexError):
            continue
    return max(ids, default=0) + 1


def _fetch_pending_batches(
    client: NCBIClient,
    *,
    run_dir: Path,
    manifest: dict[str, Any],
    pmid_topics: dict[str, set[str]],
    covered_pmids: set[str],
    records: dict[str, PubMedRecordInspection],
    save: Any,
) -> None:
    pending = sorted(set(pmid_topics) - covered_pmids, key=int)
    batch_size = client.config.efetch_batch_size

    for offset in range(0, len(pending), batch_size):
        requested_pmids = pending[offset : offset + batch_size]
        batch_id = f"efetch_{_next_batch_id(manifest):06d}"
        relative_path = f"batches/{batch_id}.xml"
        batch: dict[str, Any] = {
            "batch_id": batch_id,
            "status": "planned",
            "requested_pmids": requested_pmids,
            "returned_pmids": [],
            "missing_pmids": [],
            "unexpected_pmids": [],
            "file": relative_path,
            "sha256": None,
            "bytes": None,
            "resolved": False,
        }
        manifest["batches"].append(batch)
        save()
        batch["status"] = "in_progress"
        save()

        try:
            raw_xml = client.efetch(requested_pmids)
            inspection = inspect_efetch_xml(raw_xml)
            returned_pmids = [record.pmid for record in inspection.records]
            returned_set = set(returned_pmids)
            requested_set = set(requested_pmids)
            batch["returned_pmids"] = returned_pmids
            batch["missing_pmids"] = sorted(requested_set - returned_set, key=int)
            batch["unexpected_pmids"] = sorted(returned_set - requested_set, key=int)
            batch["record_count"] = inspection.record_count
            batch["records_with_abstracts"] = inspection.records_with_abstracts
            batch["records_without_abstracts"] = inspection.records_without_abstracts
            batch["records_without_publication_dates"] = (
                inspection.records_without_publication_dates
            )

            final_path = _batch_path(run_dir, relative_path)
            _atomic_create(final_path, raw_xml)
            batch["sha256"] = _sha256(raw_xml)
            batch["bytes"] = len(raw_xml)
            batch["status"] = (
                "completed"
                if returned_set == requested_set
                and len(returned_pmids) == len(set(returned_pmids))
                else "partial"
            )
            for record in inspection.records:
                if record.pmid in requested_set:
                    covered_pmids.add(record.pmid)
                    records[record.pmid] = record
        except (NCBIError, OSError, ValueError, AcquisitionError) as error:
            batch["status"] = "failed"
            batch["error"] = str(error)[:500]
            _append_error(
                manifest,
                stage="efetch",
                message=str(error),
                batch_id=batch_id,
            )

        requested_set = set(requested_pmids)
        batch["resolved"] = (
            requested_set.issubset(covered_pmids)
            and not batch.get("unexpected_pmids")
        )
        save()


def _update_counts(
    manifest: dict[str, Any],
    pmid_topics: dict[str, set[str]],
    covered_pmids: set[str],
    records: dict[str, PubMedRecordInspection],
) -> None:
    manifest["counts"] = {
        "unique_pmids": len(pmid_topics),
        "records_fetched": len(covered_pmids),
        "records_with_abstracts": sum(
            records[pmid].abstract_status == "present"
            for pmid in covered_pmids
            if pmid in records
        ),
        "records_without_abstracts": sum(
            records[pmid].abstract_status != "present"
            for pmid in covered_pmids
            if pmid in records
        ),
        "records_without_publication_dates": sum(
            records[pmid].publication_date_status == "missing"
            for pmid in covered_pmids
            if pmid in records
        ),
    }


def _finalize_status(
    manifest: dict[str, Any],
    pmid_topics: dict[str, set[str]],
    covered_pmids: set[str],
) -> None:
    searches_complete = all(
        topic_state["status"] == "completed"
        for topic_state in manifest["topics"].values()
    )
    all_batches_resolved = all(
        batch.get("resolved", False) for batch in manifest["batches"]
    )
    if (
        searches_complete
        and covered_pmids == set(pmid_topics)
        and all_batches_resolved
    ):
        manifest["status"] = "completed"
        manifest["completed_at"] = _utc_now()
    elif covered_pmids or any(
        topic_state.get("retrieved_unique_pmids", 0)
        for topic_state in manifest["topics"].values()
    ):
        manifest["status"] = "partial"
        manifest["completed_at"] = None
    else:
        manifest["status"] = "failed"
        manifest["completed_at"] = None


def _mapping_from_completed_searches(
    run_dir: Path,
    manifest: dict[str, Any],
    topics: Sequence[PubMedTopic],
) -> dict[str, set[str]] | None:
    if not all(
        manifest["topics"].get(topic.key, {}).get("status") == "completed"
        for topic in topics
    ):
        return None
    path = run_dir / manifest.get("pmid_topics_file", "pmid_topics.jsonl")
    try:
        mapping = _read_pmid_topics(path, manifest.get("pmid_topics_sha256"))
    except AcquisitionError:
        return None
    if len(mapping) != manifest.get("counts", {}).get("unique_pmids"):
        return None
    return mapping


def acquire_pubmed(
    client: NCBIClient,
    *,
    output_root: Path | None = None,
    topics: Sequence[PubMedTopic] = PUBMED_TOPICS,
    search_page_size: int = DEFAULT_SEARCH_PAGE_SIZE,
    max_uids_per_window: int = PUBMED_UID_RETRIEVAL_LIMIT,
    new_run: bool = False,
) -> dict[str, Any]:
    """Acquire each unique topic-matched PMID once and preserve its raw XML."""
    if not topics:
        raise ValueError("At least one PubMed topic is required.")
    if len({topic.key for topic in topics}) != len(topics):
        raise ValueError("PubMed topic keys must be unique.")
    if not 1 <= search_page_size <= MAX_ESEARCH_RETMAX:
        raise ValueError(
            f"search_page_size must be between 1 and {MAX_ESEARCH_RETMAX}."
        )
    if not 1 <= max_uids_per_window <= PUBMED_UID_RETRIEVAL_LIMIT:
        raise ValueError(
            "max_uids_per_window must be between 1 and 10,000."
        )

    if output_root is None:
        project_root = Path(__file__).resolve().parents[3]
        output_root = project_root / "data" / "raw" / "pubmed"
    output_root = output_root.resolve()
    fingerprint = _configuration_fingerprint(
        topics,
        search_page_size=search_page_size,
        efetch_batch_size=client.config.efetch_batch_size,
        max_uids_per_window=max_uids_per_window,
    )
    run_dir, manifest, resumed = _open_run(
        output_root,
        fingerprint,
        topics,
        search_page_size=search_page_size,
        efetch_batch_size=client.config.efetch_batch_size,
        max_uids_per_window=max_uids_per_window,
        new_run=new_run,
    )
    previous_completed_at = manifest.get("completed_at")
    was_completed = resumed and manifest.get("status") == "completed"
    save = lambda: _write_manifest(run_dir, manifest)
    manifest["status"] = "in_progress"
    manifest["completed_at"] = None
    save()

    pmid_topics = _mapping_from_completed_searches(run_dir, manifest, topics)
    if pmid_topics is None:
        pmid_topics = {}
        for topic in topics:
            topic_state = manifest["topics"][topic.key]
            _search_topic(
                client,
                topic=topic,
                topic_state=topic_state,
                pmid_topics=pmid_topics,
                search_page_size=search_page_size,
                max_uids_per_window=max_uids_per_window,
                save=save,
            )
            save()
        manifest["pmid_topics_sha256"] = _write_pmid_topics(run_dir, pmid_topics)
        save()

    covered_pmids, records, batches_valid = _verify_batches(run_dir, manifest, save)
    if was_completed and batches_valid:
        if covered_pmids == set(pmid_topics) and all(
            batch.get("resolved", False) for batch in manifest["batches"]
        ):
            _update_counts(manifest, pmid_topics, covered_pmids, records)
            manifest["status"] = "completed"
            manifest["completed_at"] = previous_completed_at or _utc_now()
            save()
            return manifest

    _fetch_pending_batches(
        client,
        run_dir=run_dir,
        manifest=manifest,
        pmid_topics=pmid_topics,
        covered_pmids=covered_pmids,
        records=records,
        save=save,
    )
    for batch in manifest["batches"]:
        requested = set(batch.get("requested_pmids", []))
        batch["resolved"] = (
            requested.issubset(covered_pmids)
            and not batch.get("unexpected_pmids")
        )

    _update_counts(manifest, pmid_topics, covered_pmids, records)
    _finalize_status(manifest, pmid_topics, covered_pmids)
    save()
    logger.info(
        "PubMed acquisition %s: status=%s, unique_pmids=%d, records_fetched=%d",
        manifest["run_id"],
        manifest["status"],
        manifest["counts"]["unique_pmids"],
        manifest["counts"]["records_fetched"],
    )
    return manifest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Acquire PubMed records and preserve raw EFetch XML."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Output root (default: repository data/raw/pubmed).",
    )
    parser.add_argument(
        "--search-page-size",
        type=int,
        default=DEFAULT_SEARCH_PAGE_SIZE,
        help=f"ESearch page size (1-{MAX_ESEARCH_RETMAX}).",
    )
    parser.add_argument(
        "--new-run",
        action="store_true",
        help="Create a fresh snapshot instead of resuming a matching run.",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    client = NCBIClient(NCBIConfig.from_environment())
    try:
        manifest = acquire_pubmed(
            client,
            output_root=args.output_dir,
            search_page_size=args.search_page_size,
            new_run=args.new_run,
        )
    finally:
        client.close()

    print(
        "Acquisition "
        f"{manifest['status']}: unique PMIDs={manifest['counts']['unique_pmids']}, "
        f"records fetched={manifest['counts']['records_fetched']}, "
        f"records with abstracts={manifest['counts']['records_with_abstracts']}, "
        f"run_id={manifest['run_id']}"
    )
    return 0 if manifest["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
