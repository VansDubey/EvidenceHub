from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from data_engineering.pubmed.parser import PubMedArticleRecord

from .normalize import NormalizedDate, normalize_text


@dataclass(frozen=True)
class RuleResult:
    rule_name: str
    passed: bool
    observed: str
    expected: str
    category: str


def evaluate_quality_rules(
    article: PubMedArticleRecord,
    normalized_date: NormalizedDate,
    topic_count: int,
) -> tuple[RuleResult, ...]:
    title = normalize_text(article.title)
    abstract = normalize_text(article.abstract_text)
    status_known = article.abstract_status in {"present", "empty", "missing"}
    abstract_consistent = (
        (article.abstract_status == "present" and bool(abstract))
        or (
            article.abstract_status in {"empty", "missing"}
            and not abstract
        )
    )
    mesh_complete = all(
        heading.descriptor_ui and normalize_text(heading.descriptor_name)
        for heading in article.mesh_headings
    )
    text_eligible = is_text_use_eligible(article)
    return (
        RuleResult(
            "title_present",
            bool(title),
            "present" if title else "missing_or_empty",
            "non-empty normalized title",
            "article_metadata",
        ),
        RuleResult(
            "abstract_status_consistent",
            status_known and abstract_consistent,
            f"{article.abstract_status}:{'non_empty' if abstract else 'empty'}",
            "status agrees with normalized abstract text",
            "abstract",
        ),
        RuleResult(
            "abstract_text_eligible",
            text_eligible,
            "eligible" if text_eligible else article.abstract_status,
            "present abstract with non-empty normalized text",
            "abstract",
        ),
        RuleResult(
            "publication_date_parseable",
            normalized_date.precision != "invalid",
            normalized_date.precision,
            "valid, partial, recognized range/season, or explicitly missing date",
            "publication_date",
        ),
        RuleResult(
            "publication_year_in_range",
            normalized_date.year_in_range is not False,
            (
                "unknown"
                if normalized_date.year_in_range is None
                else "in_range"
                if normalized_date.year_in_range
                else "out_of_range"
            ),
            "1950 through the current year when a single year is known",
            "publication_date",
        ),
        RuleResult(
            "mesh_descriptors_identified",
            bool(mesh_complete),
            "all_identified" if mesh_complete else "missing_descriptor_id_or_name",
            "each supplied descriptor has both UI and name",
            "mesh",
        ),
        RuleResult(
            "topic_associated",
            topic_count > 0,
            str(topic_count),
            "at least one acquisition topic link",
            "topic_link",
        ),
    )


def is_text_use_eligible(article: PubMedArticleRecord) -> bool:
    return (
        article.abstract_status == "present"
        and bool(normalize_text(article.abstract_text))
    )


def issue_payload(
    *,
    run_id: str,
    pmid: str | None,
    source_batch_id: str,
    code: str,
    category: str,
    message: str,
    record_index: int | None = None,
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "pmid": pmid,
        "source_batch_id": source_batch_id,
        "record_index": record_index,
        "issue_code": code,
        "category": category,
        "message": message,
    }
