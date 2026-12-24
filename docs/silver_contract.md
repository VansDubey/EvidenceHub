# Silver layer contract

## Scope and input gate

Silver is a local, read-only transformation over a completed PubMed Bronze run.
It first calls `validate_bronze_run`; a run-level failure, quarantined batch,
missing batch, or checksum mismatch stops processing before Silver rows are
written. The pipeline reads one validated XML batch at a time and never opens
the whole XML collection as one document.

Run it from `backend`:

```powershell
.\.venv\Scripts\python.exe -m data_engineering.silver.pipeline `
  ..\data\raw\pubmed\runs\<run_id>
```

Default output is `data/silver/pubmed/<run_id>/silver.duckdb` and
`sample_manifest.json`. Both are ignored by Git. Use `--output-dir` to place
output elsewhere, `--sample-seed` to select a different deterministic sample,
and `--sample-size` to change the requested size. The known snapshot's HBB and
TP53 abstract-bearing counts are enforced by default; `--skip-snapshot-count-check`
is intended only for non-production fixtures. The default sample seed is
`evidencehub-ec27-09-v1`; keep it stable to reproduce the initial sample.

## Article and relation tables

All tables are local DuckDB tables scoped by `run_id`.

| Table | Grain and key | Contract |
|---|---|---|
| `articles` | One row per `(run_id, pmid)` | Raw and normalized title, abstract, journal, book title and DOI; abstract status; primary date fields; `source_run_id`, `source_batch_id`; `text_use_eligible` |
| `article_dates` | One row per article date candidate | Source, raw components/text, parsed year/month/day, precision, optional `publication_date`, and year-range result |
| `article_authors` | One row per article author position | Name parts, collective name, identifiers JSON and source batch |
| `article_abstract_sections` | One row per abstract section position | Original label/category and normalized text |
| `article_publication_types` | One row per publication-type position | UI, name and major-topic marker |
| `article_topics` | One row per `(run_id, pmid, topic_key)` | Deduplicated links from `pmid_topics.jsonl`; topic overlaps remain separate links |
| `article_mesh_terms` | One row per `(run_id, pmid, descriptor_ui)` | Descriptor UI/name and a deterministic JSON union of qualifier UI/name/major-topic values |
| `silver_run_summary` | One row per run | Reconciled article, relation, quality, topic and sample counts plus source fingerprint |
| `embedding_sample_pmids` | One row per `(run_id, sample_id, pmid)` | Selected PMID and deterministic sample rank |

Every inserted article retains parser lineage. Repeated MeSH descriptors are
collapsed by descriptor UI; their qualifiers are unioned and sorted. Article
identity is PMID. For tolerant parser input, the first structurally valid
record in source order wins; subsequent duplicate PMIDs are issues. The Bronze
validator rejects duplicates in a real run, so Silver will not consume such a
run.

## Text and DOI normalization

`normalize_text` applies Unicode NFC and collapses runs of whitespace while
retaining raw parsed values beside normalized values. `normalize_doi` removes
the `doi:` label and common DOI resolver prefixes, URL-decodes the suffix,
trims trailing citation punctuation, validates the `10.<registrant>/<suffix>`
shape, and stores the normalized DOI case-insensitively.

## Publication dates

`article_dates` preserves all candidates in source order. The primary article
date is the first day-precision candidate; otherwise it is the first recognized
partial, range, or season candidate, then the first candidate. The raw date
text, components and source are retained.

| Precision | Interpretation |
|---|---|
| `day` | Valid year, month and day; `publication_date` is populated |
| `month` | Valid year and month, no day; `publication_date` is null |
| `year` | A single valid-format year only; month/day stay null |
| `range` | Explicit year or month range; no endpoint is chosen |
| `season` | Explicit PubMed season; no month/day is fabricated |
| `invalid` | Present but malformed/inconsistent date components |
| `missing` | No date supplied |

Single years are flagged unless they fall from 1950 through the current
calendar year. The source value is never rewritten to force it into that range.

## Quality outcomes

`quality_results` has one row per article and reports `valid` or `flagged`.
`quality_rule_results` has one result for every article/rule pair.
`quality_issues` records failed rules and non-article issues such as parse
failures and orphan topic links. The pipeline verifies
`valid_article_count + flagged_article_count = article_count` before commit.

| Rule | Pass condition |
|---|---|
| `title_present` | Normalized title is non-empty |
| `abstract_status_consistent` | Status is recognized and agrees with normalized abstract content |
| `abstract_text_eligible` | Abstract is present and non-empty after normalization |
| `publication_date_parseable` | Date is valid, partial, recognized range/season, or explicitly missing |
| `publication_year_in_range` | Any single parsed year is between 1950 and current year |
| `mesh_descriptors_identified` | Every supplied MeSH descriptor has UI and name; no headings is allowed |
| `topic_associated` | At least one acquisition topic link exists |

Abstract-less records remain in `articles`, with `text_use_eligible = false`.
Issues are explicit rows; records are not silently dropped.

## Sample selection

The default sample contains exactly 8,000 unique PMIDs with non-empty abstracts.
All eligible HBB and TP53 candidates are selected first and globally
deduplicated. The remaining slots are divided equally between BRCA1, CFTR and
EGFR in that fixed order. Within each stratum, candidates are ranked by
`SHA-256(seed + PMID)` (UTF-8 concatenation, PMID tie-break); already-selected
PMIDs are skipped and the stratum scan continues until its quota is filled.
The algorithm fails clearly if an equal allocation cannot be satisfied.

`article_topics` remains the full source relation, so a selected PMID retains
all topic associations, not only the stratum from which it was selected. The
manifest contains the seed, rule version, selected PMID list, its SHA-256,
stratum counts, final topic-membership counts, source run ID and eligibility
check.

## Idempotency, errors and verification

Silver replaces all rows for the same `run_id` inside one DuckDB transaction,
using stable primary keys and deterministic values. Identical reruns therefore
leave every table's deterministic row-content digest unchanged (the DuckDB file
itself is not promised to be byte-identical). The sample manifest is written
through a temporary file and atomic replacement after the transaction.

Record-level semantic errors in otherwise parseable XML are captured and later
records continue. Malformed XML or an unexpected root cannot be resumed safely;
the Bronze validator quarantines the run before Silver. The full-run command
reports per-topic counts against the acquisition manifest, abstract/date
counts, MeSH totals, quality outcomes, sample checksum and elapsed time. Its
peak-memory field is the operating system's peak process working set in bytes.

The decisions and rationale are recorded in
[ADR-003](./adr/ADR-003-silver-transform-decisions.md). The 8,000-record
full-data/sample policy is in
[ADR-001](./adr/ADR-001-data-volume-policy.md).
