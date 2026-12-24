# ADR-002: Preserve PubMed XML as immutable Bronze files

- **Status:** Accepted
- **Decision date:** 2026-12-20
- **Scope:** Phase 2 Bronze landing and source lineage

## Context

EvidenceHub's completed PubMed snapshot is a set of original EFetch XML
responses, grouped into checksummed batches. The XML is the source evidence
from which later Silver records must be reproducible. Bronze also needs to
preserve the acquisition manifest, PMID-topic map, and run summary. The local
fallback and Databricks Unity Catalog Volume must use the same run-relative
layout.

## Options considered

1. **Keep the EFetch XML files unchanged in a Volume.** This preserves the
   exact source response, supports checksums and replay, and avoids a second
   large representation. Downstream parsing is required before analytical
   queries can use the article fields.
2. **Parse the XML directly into Parquet/Delta and discard the XML.** This
   makes structured data easier to query, but loses the exact source payload
   and makes parser changes or disputes difficult to reproduce.
3. **Keep XML and also create a parsed Bronze Delta copy.** This retains source
   evidence, but adds storage and introduces two Bronze representations before
   the Silver schema and validation rules are established.

## Decision

Choose option 1 for Phase 2. Bronze stores immutable raw XML batches alongside
the acquisition manifest, topic map, and run summary. The raw XML itself is
not converted to Parquet or Delta. Later structured article records belong in
Silver; they retain `source_run_id`, `source_batch_id`, and `pmid` so each row
can be traced to a checksummed source file.

Catalog, schema, and Volume names are deployment configuration, not constants.
The local fallback mirrors `/Volumes/<catalog>/<schema>/<volume>/runs/<run_id>/`
under `data/raw/pubmed/runs/<run_id>/`.

## Consequences

- The complete acquisition remains available for reprocessing and audit.
- Checksum and file-size verification can stream each batch without loading the
  full dataset into memory.
- Raw XML is not directly queryable as a table; Silver parsing is required.
- The acquisition manifest preserves per-batch PMID lists, so a PMID can be
  mapped to its source batch without parsing XML. The Silver parser still
  records `source_batch_id` on each normalized row.
- A future publisher must refuse to overwrite an existing run unless every
  expected artifact is checksum-identical. New acquisitions use new run IDs.

## Validation

- Local and Volume layouts use the same run-relative file names.
- Every inventory batch records its source path, SHA-256, byte count, PMID
  counts, status, and resolution flag.
- Verification fails for changed or missing files, inconsistent manifest
  counts, an incomplete run, or an unexpected file in the immutable run
  folder.
- No transformation or database write occurs in the Bronze inventory step.
