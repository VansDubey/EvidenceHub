# Gold Layer Contract

## Scope and Input Gate

Gold is a local, deterministic transformation that reads a completed Silver DuckDB database (`data/silver/pubmed/<run_id>/silver.duckdb`) in **strictly read-only mode** (`ATTACH ... (READ_ONLY)`) and writes business-ready analytical tables to `data/gold/pubmed/<run_id>/gold.duckdb`.

- `silver.duckdb` and `data/raw/pubmed/` are **never** modified.
- Gold refuses to write if `silver_run_summary` has no committed row for the requested `run_id`, or if the output directory targets `data/raw/` or `data/silver/`.
- All Gold tables are scoped by `run_id` and replaced atomically inside a single DuckDB transaction (`DELETE WHERE run_id = ?` followed by vectorized `INSERT INTO ... SELECT ...`), making reruns idempotent.

Run from `backend/`:

```powershell
.\.venv\Scripts\python.exe -m data_engineering.gold.pipeline `
  ..\data\silver\pubmed\<run_id>\silver.duckdb
```

---

## Gold Tables

### 1. `topic_year_trends`

- **Grain:** One row per `(run_id, topic_slug, publication_year)`.
- **Purpose:** Publication trend analytics per gene–disease topic and publication year (`FR-M03`, `AC-02`).

| Column | Type | Nullable | Description |
|---|---|---|---|
| `run_id` | `VARCHAR` | No | Source acquisition/Silver run identifier |
| `topic_slug` | `VARCHAR` | No | Lowercase topic key (`brca1`, `cftr`, `egfr`, `hbb`, `tp53`) |
| `publication_year` | `INTEGER` | Yes | Parsed single publication year from `silver.articles.publication_year` |
| `article_count` | `BIGINT` | No | Distinct articles (`COUNT(DISTINCT pmid)`) for `(topic_slug, publication_year)` |
| `abstract_present_count` | `BIGINT` | No | Distinct articles with `abstract_status = 'present'` and `text_use_eligible = true` |
| `sampled_article_count` | `BIGINT` | No | Distinct articles present in `silver.embedding_sample_pmids` |

**Null & edge-case rules:**
- Articles without a single parseable year (e.g., `date_precision` in `invalid`, `range`, `missing`, or yearless `season`) keep `publication_year = NULL` in their own explicit bucket — no year is ever invented or dropped.
- Ahead-of-print years outside 1950–current year (e.g., `2027`, 12 articles in snapshot `20261220T054033Z_b4b2487608`) are preserved as-is in `topic_year_trends` so `SUM(article_count)` per `topic_slug` reconciles **exact-0-diff** against Silver `article_topics` distinct PMID counts (`AC-02`). Downstream charts may filter `publication_year IS NOT NULL` when plotting time series.
- Because articles may match multiple topics (`103` cross-topic PMIDs in the current snapshot), per-topic counts are not additive across topics; global unique article counts come from `article_search_view`.

### 2. `article_search_view`

- **Grain:** One row per `(run_id, pmid)` (`PRIMARY KEY (run_id, pmid)`).
- **Purpose:** Searchable, denormalized article serving table with topic links, publication types, MeSH terms, quality status, and embedding-sample membership (`FR-M04`).

| Column | Type | Nullable | Description |
|---|---|---|---|
| `run_id` | `VARCHAR` | No | Source run identifier |
| `pmid` | `VARCHAR` | No | PubMed identifier |
| `title` | `VARCHAR` | Yes | Normalized article title |
| `abstract_text` | `VARCHAR` | Yes | Normalized abstract text (`NULL` when missing/empty) |
| `journal` | `VARCHAR` | Yes | Normalized journal title (`silver.articles.journal_title`) |
| `publication_year` | `INTEGER` | Yes | Parsed single publication year (`NULL` when unavailable) |
| `publication_date` | `DATE` | Yes | Exact `YYYY-MM-DD` date (`NULL` unless `date_precision = 'day'`) |
| `date_precision` | `VARCHAR` | No | `day`, `month`, `year`, `range`, `season`, `invalid`, or `missing` |
| `primary_topic` | `VARCHAR` | No | Deterministic primary topic (`MIN(topic_key)` alphabetically) |
| `topic_slugs` | `VARCHAR` | No | Sorted JSON array of all linked `topic_key` values |
| `publication_types` | `VARCHAR` | No | Sorted JSON array of distinct normalized publication type names |
| `mesh_terms` | `VARCHAR` | No | Sorted JSON array of distinct MeSH descriptor names |
| `in_embedding_sample` | `BOOLEAN` | No | `true` iff `(run_id, pmid)` is in `silver.embedding_sample_pmids` |
| `quality_status` | `VARCHAR` | No | `valid` or `flagged` from `silver.quality_results` |

### 3. `mesh_term_frequency`

- **Grain:** One row per `(run_id, topic_slug, descriptor_name)` (`PRIMARY KEY (run_id, topic_slug, descriptor_name)`).
- **Purpose:** MeSH descriptor prevalence per topic for analytics and filtering.

| Column | Type | Nullable | Description |
|---|---|---|---|
| `run_id` | `VARCHAR` | No | Source run identifier |
| `topic_slug` | `VARCHAR` | No | Lowercase topic key |
| `descriptor_name` | `VARCHAR` | No | Normalized MeSH descriptor name |
| `article_count` | `BIGINT` | No | Distinct articles linked to both `topic_slug` and `descriptor_name` |

### 4. `data_quality_results`

- **Grain:** One row per `(run_id, rule_name)` (`PRIMARY KEY (run_id, rule_name)`).
- **Purpose:** Persisted summary of all 7 Silver data-quality rules, surfaced in the application API and dashboard.

| Column | Type | Nullable | Description |
|---|---|---|---|
| `run_id` | `VARCHAR` | No | Source run identifier |
| `rule_name` | `VARCHAR` | No | Silver quality rule name (7 rules) |
| `passed_count` | `BIGINT` | No | Articles passing the rule |
| `failed_count` | `BIGINT` | No | Articles failing the rule |
| `total_count` | `BIGINT` | No | `passed_count + failed_count` (must equal total `articles`) |
| `pass_rate` | `DOUBLE` | No | `ROUND(passed_count * 100.0 / total_count, 4)` |
| `status` | `VARCHAR` | No | `'passed'` if `failed_count = 0`, else `'warning'` |

---

## Reconciliation & Idempotency Rules

1. `article_search_view` row count equals `silver_run_summary.article_count` (`53,200` for snapshot `20261220T054033Z_b4b2487608`) with `COUNT(DISTINCT pmid) = COUNT(*)`.
2. `article_search_view` rows with `in_embedding_sample = true` equal `8,000` (including all `237` abstract-bearing HBB and `884` abstract-bearing TP53 records).
3. `SUM(article_count)` per `topic_slug` in `topic_year_trends` equals `COUNT(DISTINCT pmid)` per `topic_key` in `silver.article_topics`.
4. Every row in `data_quality_results` satisfies `passed_count + failed_count = total_count = article_count`.
5. Re-running Gold for the same `run_id` replaces all rows inside one transaction and yields identical table row counts and deterministic SHA-256 content digests.
