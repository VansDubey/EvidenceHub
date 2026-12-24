from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence


SELECTION_TOPICS = ("brca1", "cftr", "egfr")
MANDATORY_TOPICS = ("hbb", "tp53")
ALL_TOPICS = ("brca1", "cftr", "egfr", "hbb", "tp53")


@dataclass(frozen=True)
class SampleSelection:
    pmids: tuple[str, ...]
    checksum: str
    stratum_counts: Mapping[str, int]
    topic_membership_counts: Mapping[str, int]


def _rank_key(seed: str, pmid: str) -> tuple[str, str]:
    digest = hashlib.sha256((seed + pmid).encode("utf-8")).hexdigest()
    return digest, pmid


def select_embedding_sample(
    eligible_pmids: set[str],
    topics_by_pmid: Mapping[str, set[str]],
    *,
    seed: str,
    sample_size: int = 8000,
) -> SampleSelection:
    if not seed:
        raise ValueError("Sample seed must be non-empty.")
    if sample_size <= 0:
        raise ValueError("Sample size must be positive.")
    mandatory = {
        pmid
        for pmid in eligible_pmids
        if set(topics_by_pmid.get(pmid, ())) & set(MANDATORY_TOPICS)
    }
    remaining = sample_size - len(mandatory)
    if remaining < 0 or remaining % len(SELECTION_TOPICS):
        raise ValueError(
            "Sample size minus mandatory candidates must divide equally "
            "across BRCA1, CFTR, and EGFR."
        )
    quota = remaining // len(SELECTION_TOPICS)
    selected = set(mandatory)
    strata_counts: dict[str, int] = {}
    for topic in SELECTION_TOPICS:
        ranked_candidates = sorted(
            (
                pmid
                for pmid in eligible_pmids
                if topic in topics_by_pmid.get(pmid, set())
                and pmid not in selected
            ),
            key=lambda pmid: _rank_key(seed, pmid),
        )
        if len(ranked_candidates) < quota:
            raise ValueError(
                f"Topic {topic} has only {len(ranked_candidates)} unselected "
                f"eligible candidates; {quota} are required."
            )
        chosen = ranked_candidates[:quota]
        selected.update(chosen)
        strata_counts[topic] = len(chosen)

    if len(selected) != sample_size:
        raise ValueError(
            f"Sample has {len(selected)} PMIDs; expected {sample_size}."
        )
    topic_counts = {
        topic: sum(topic in topics_by_pmid.get(pmid, set()) for pmid in selected)
        for topic in ALL_TOPICS
    }
    absent_topics = [topic for topic, count in topic_counts.items() if not count]
    if absent_topics:
        raise ValueError(
            "Selected sample has no records for topic(s): "
            + ", ".join(absent_topics)
        )
    ordered_pmids = tuple(sorted(selected))
    checksum = hashlib.sha256(
        ("\n".join(ordered_pmids) + "\n").encode("utf-8")
    ).hexdigest()
    return SampleSelection(
        pmids=ordered_pmids,
        checksum=checksum,
        stratum_counts=strata_counts,
        topic_membership_counts=topic_counts,
    )


def sample_manifest(
    selection: SampleSelection,
    *,
    run_id: str,
    seed: str,
    sample_size: int,
) -> dict[str, object]:
    return {
        "schema_version": 1,
        "sample_id": f"{run_id}-sample-{sample_size}-{seed}",
        "source_run_id": run_id,
        "seed": seed,
        "target_size": sample_size,
        "selection_rule_version": "sha256-seed-pmid-equal-topic-strata-v1",
        "selected_pmids": list(selection.pmids),
        "selected_pmids_sha256": selection.checksum,
        "stratum_counts": dict(sorted(selection.stratum_counts.items())),
        "topic_membership_counts": dict(
            sorted(selection.topic_membership_counts.items())
        ),
        "abstract_eligibility": {
            "passed": True,
            "selected_count": len(selection.pmids),
            "unique_count": len(set(selection.pmids)),
            "all_with_nonempty_abstract": True,
            "selected_without_nonempty_abstract": 0,
        },
    }


def write_sample_manifest(path: Path, payload: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as target:
            temporary_path = Path(target.name)
            target.write(encoded)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary_path, path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
