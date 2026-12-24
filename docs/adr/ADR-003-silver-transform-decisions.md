# ADR-003: Silver parsing, quality, and sample decisions

- **Status:** Accepted
- **Decision date:** 2026-12-23
- **Scope:** Local Silver transformation for validated PubMed runs

## Context

Phase 3 must transform the full immutable Bronze snapshot with bounded memory,
preserve source lineage, retain usable article metadata, and produce a
reproducible abstract-eligible sample. Local execution uses the existing DuckDB
dependency; this decision does not authorize or require Databricks writes.

## Decisions

### Record errors and duplicate PMIDs

- Silver runs only after the Bronze validator reports the entire run passed and
  each batch valid. An ineligible run is rejected before Silver data is written.
- A well-formed XML batch is parsed record by record. A record-level parse
  failure is written to the issue dataset and parsing continues with later
  records. Malformed XML or a wrong document root cannot be safely resumed at a
  later record boundary, so the batch/run fails Bronze validation and is not
  consumed by Silver.
- When the tolerant parser receives duplicate PMIDs, the first structurally
  valid record in source order wins and each later occurrence is reported.
  Bronze validation independently rejects duplicates in the actual run, so
  this policy is a defensive parser rule and does not permit duplicate source
  data into the production Silver run.

### Date choice and normalization

- Preserve every raw date candidate and its source in `article_dates`.
- Choose the primary article date as the first day-precision candidate in XML
  order; if none exists, choose the first recognized partial/range/season
  candidate, then the first candidate, or an explicit missing value.
- Normalize title, abstract, journal, book, author, MeSH and publication-type
  display text to Unicode NFC with whitespace collapsed. Preserve raw title,
  abstract, journal, book, DOI and date values alongside normalized values.
- A `publication_date` is populated only for a valid day-level date. Never
  fill missing month/day values. Explicit years outside 1950 through the current
  year are preserved and flagged by quality results, not corrected.

### MeSH qualifiers and repeated descriptors

- `article_mesh_terms` is keyed by `(run_id, pmid, descriptor_ui)`, so a
  repeated descriptor yields one article/descriptor row.
- Preserve the union of qualifier UI, name and major-topic values as a
  deterministically sorted JSON list on that row. Keep the descriptor UI and
  descriptor name as first-class columns.
- A descriptor without both UI and name is not inserted into the bridge and is
  reported by the `mesh_descriptors_identified` quality rule.

### Idempotency and provenance

- DuckDB tables are scoped by `run_id`; article identity is PMID and bridge
  identities are composite keys. A rerun replaces all rows for the source run
  inside one transaction, then writes the deterministic sample manifest
  atomically. Reprocessing an identical input therefore leaves table contents
  unchanged and does not multiply rows.
- Article and child relations retain `run_id` and source batch lineage where
  applicable. The raw run is read-only and remains the source of truth.

### Quality and text eligibility

- `quality_results` has one overall row per parsed article. A row is `flagged`
  if any named rule fails; `valid + flagged` must equal the article count.
- `quality_rule_results` records one pass/fail outcome per article and rule.
  `quality_issues` stores failed rules, parser exceptions and orphan topic
  links. Optional missing values remain explicit rather than being dropped.
- An article is text-use eligible only when its abstract status is `present`
  and its normalized abstract is non-empty. A missing/empty abstract is
  traceable and flagged for text-dependent use, not deleted.

### Deterministic embedding sample

- Include every eligible PMID linked to HBB or TP53, globally deduplicated.
- Allocate remaining slots equally to the BRCA1, CFTR and EGFR selection
  strata in that fixed order. Rank each candidate with
  `SHA-256(seed + PMID)`, skip already-selected PMIDs, and continue within the
  current stratum until its quota is filled.
- Keep every selected PMID's complete source topic links in `article_topics`.
  The sample manifest reports both stratum allocation counts and final
  per-topic linked counts.
- Require the requested size minus mandatory records to divide evenly by
  three; fail explicitly if candidate supply cannot meet the quotas. The
  default target is 8,000 and the configured seed is recorded in the manifest.
- This refines the sample tie-break wording in ADR-001; it does not change the
  full-snapshot Bronze/Silver population or the 8,000-record target.

## Consequences

- The transformation can be replayed locally without network access or new
  packages. XML is read one batch at a time; the topic map and normalized rows
  are small structured data, not a second in-memory copy of all XML.
- A Bronze-invalid run cannot produce publishable Silver output. Record-level
  issue capture remains available for tolerant parsing and offline fixtures.
- Date precision, data-quality flags and text-use eligibility are explicit for
  downstream consumers. The sample is not a substitute for the full Silver
  article/topic population.

## Validation

- Unittest fixtures cover parser recovery and duplicate behavior, all date
  precisions, normalization, topic/MeSH deduplication, quality rule pass/fail,
  sample determinism and idempotent reruns.
- Full-run acceptance requires the Bronze validator to pass all batches, the
  Silver tables to reconcile to the acquisition manifest, the expected HBB and
  TP53 abstract-bearing counts to match, and a second run to leave every table
  unchanged.
