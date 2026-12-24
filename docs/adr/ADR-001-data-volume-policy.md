# ADR-001: Hybrid full-data processing and sampled embeddings

- **Status:** Accepted
- **Decision date:** 2026-12-20
- **Scope:** EvidenceHub data engineering and the downstream initial RAG corpus

## Context

The verified PubMed snapshot contains 53,200 unique PMIDs, 50,847 records with
non-empty abstracts, 266 checksummed XML batches, and 53,303 article-topic
associations. Its raw XML occupies about 1.01 GB. The assignment requires at
least 5,000 unique abstracts, while embedding every eligible abstract on an
8 GB laptop would add avoidable time and compute cost.

The per-topic counts below count unique PMIDs with non-empty abstracts linked
to each topic. Because articles can match multiple topic queries, these
per-topic counts are not additive.

| Topic | Abstract-eligible unique PMIDs |
|---|---:|
| BRCA1 | 15,866 |
| CFTR | 12,822 |
| EGFR | 21,139 |
| HBB | 237 |
| TP53 | 884 |
| **Global unique total** | **50,847** |

HBB and TP53 have no PMID overlap with each other in this snapshot. Their
combined mandatory sample set is 1,121 unique PMIDs. Of these, 78 also have a
BRCA1, CFTR, or EGFR association. All source topic associations must be kept
when a PMID is selected.

## Options considered

1. **Use all records at every stage.** This avoids sampling and maximizes
   coverage, but embeds roughly 50,000 abstracts initially and increases
   development and compute time.
2. **Use a sample at every stage.** This reduces processing, but limits
   analytics and can discard useful evidence even though the full snapshot
   already exists.
3. **Hybrid full-data processing with sampled embeddings.** Preserve and
   process the complete collection for evidence and analytics, while using a
   smaller reproducible corpus for initial retrieval.

## Decision

Adopt option 3:

| Layer or use | Population |
|---|---|
| Bronze | Full snapshot, unchanged |
| Silver and Gold | Full snapshot, processed in bounded batches |
| PostgreSQL article records | Full snapshot, subject to the existing nullable-field and quality rules |
| Initial embeddings, RAG and agent retrieval | Deterministic sample of 8,000 unique PMIDs with non-empty abstracts |

### Sample allocation

The sample builder will:

1. Include every abstract-eligible PMID associated with HBB or TP53. For the
   current snapshot this means all 237 HBB PMIDs and all 884 TP53 PMIDs.
2. Count a PMID only once toward the 8,000 unique-record sample, even if it is
   linked to multiple topics.
3. Fill the remaining 6,879 unique sample slots with 2,293 additional PMIDs
   allocated to each of three selection strata: BRCA1, CFTR, and EGFR.
4. In the fixed order BRCA1, CFTR, then EGFR, rank each stratum's eligible
   PMIDs by `SHA-256(seed + PMID)` (with PMID as the final tie-break), skip
   PMIDs already selected by a mandatory or earlier stratum, and continue until
   that stratum contributes 2,293 new unique PMIDs. The seed and PMID are
   concatenated as UTF-8 text with no separator.
5. Preserve every selected PMID's original topic associations. The allocation
   quotas are selection strata, not per-topic association caps. Therefore,
   final topic-linked counts can exceed the 8,000 unique PMIDs and must be
   reported separately.
6. Require the seed and sample size as configuration; record both with the
   selected PMID list. The initial configured size is 8,000. Do not silently
   change the seed for an existing sample ID.

The mandatory HBB/TP53 records already carry 69 BRCA1, 2 CFTR, and 7 EGFR
links. Therefore the planned allocations imply at least 2,362 BRCA1-linked,
2,295 CFTR-linked, and 2,300 EGFR-linked sample records before any additional
cross-topic links among the other selected PMIDs. Exact final topic-linked
counts depend on the configured seed and are computed from the selected PMID
list; they are not the same as the disjoint 2,293-per-stratum allocation.

The sample manifest will contain the sample ID, source acquisition run ID,
seed, target size, selection-rule version, selected PMID list, its SHA-256,
per-topic linked counts, per-stratum allocation counts, and abstract-eligibility
validation results.

The precise skip-and-refill procedure supersedes any earlier selection-stratum
tie-break interpretation. See [ADR-003](./ADR-003-silver-transform-decisions.md)
for the Silver implementation decisions and acceptance tests.

## Consequences

- Raw XML, the acquisition manifest, and topic mapping remain the complete,
  unchanged source of truth. No acquisition data is deleted to make a smaller
  working corpus.
- Silver, Gold, analytics, and the planned PostgreSQL article population use
  all source records. Transformations must operate in bounded batches; the
  laptop must not load the complete XML collection into memory.
- The initial RAG and agent retrieval corpus contains 8,000 unique,
  non-empty-abstract PMIDs. Answers from those consumers are limited by the
  embedded sample until the corpus is expanded.
- HBB and TP53 are deliberately fully represented in the initial embedding
  sample, rather than being underrepresented by proportional sampling.
- Topic associations are multi-label relationships. A PMID included in one
  selection stratum still contributes to every topic it matched.
- Full Silver/Gold processing should run on Databricks when upload and Free
  Edition quotas permit. A local fallback must be bounded and reconcile to the
  same Gold counts.
- Expansion selects additional PMIDs from the existing Silver/Gold population;
  it does not reacquire PubMed records.

## Validation and acceptance

- The sample contains exactly 8,000 distinct PMIDs, all with non-empty
  abstracts, and includes every eligible HBB and TP53 PMID.
- Rebuilding with the same source run, seed, size, and rule version produces
  the same selected PMID list and checksum.
- Every selected PMID retains all source topic links; report unique sample
  size, selection-stratum allocations, and per-topic linked counts separately.
- Time one Silver batch and then ten batches, recording elapsed time and
  available memory measurements before estimating the full run.
- Process full Silver/Gold data batch by batch. Reconcile Gold distinct-article
  and topic-association counts against independent SQL aggregates (AC-02).
- Documentation and UI distinguish full-data search/trend analytics from
  sample-limited initial chat and agent retrieval.

## Roadmap mapping

See the policy-step-to-phase table in `Roadmap.md`. In summary:

- The decision and full-snapshot contract belong to Phases 1.4 and 2.1.
- Development sampling and Silver quality validation belong to Phase 3.
- The RAG-eligible sample and full-data analytical contracts belong to Phase 4.
- Bounded full-data processing and pilot timings belong to Phase 5.
- Default/sample versus full execution, expansion, monitoring, and user
  disclosure belong to Phase 6. Actual embedding execution is a downstream RAG
  milestone, not a Bronze/Silver/Gold transformation.
