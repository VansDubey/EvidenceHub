# EvidenceHub Runbook Metrics (Day 1: Silver Close-Out)

- **Source run:** `20261220T054033Z_b4b2487608`
- **Output directory:** `data/silver/pubmed/20261220T054033Z_b4b2487608/`
- **Raw `manifest.json` SHA-256 (verified unchanged before and after all runs):** `b6428852a54cae9d5cd1f3d6517bc27bf1d577ca8d6dbd5eb061f2a49320ccbd`

All timestamps are UTC (`2026-12-24`). Times marked `≈` are derived from a background task's finish time minus its reported duration rather than an explicit start stamp. This file contains timings, counts, digests, and commands only — no secrets, tokens, API keys, or email addresses.

---

## 1. Step Time Log (Steps 0.1 – 6.4)

| Step | Description | UTC Start | UTC End | Duration | Result |
|---|---|---|---|---|---|
| pre-protocol | 5-batch pilot with original `executemany` writer (`pilot_check`) | ≈05:54:00 | 06:08:23 | >13 min (cancelled) | Did not finish; motivated Step 1 profiling |
| 0.1 | List running python processes and shells (IDs only) | 06:35:57 | 06:35:58 | 1 s | 0 python processes; 11 shell processes left untouched |
| 0.2a | Inspect `data/silver/` folders, git branch and status | 06:40:50 | 06:40:53 | 3 s | 9 stale/partial folders, none with completed manifest |
| 0.2b | Delete the 9 stale folders by exact name | 06:54:52 | 06:54:54 | 2 s | 9 removed; `data/silver/pubmed/` empty |
| 1.1 | Read-only audit of writer, validation, and `--limit-batches` | 06:54:54 | ≈06:56:00 | ≈1 min | Confirmed `executemany` writer; validation ignored `--limit-batches` |
| 1.1 fix | External backup (54 files, no `.env`/`data/`/`.venv`) | 06:59:51 | 06:59:52 | 1 s | `C:\Users\hp\Desktop\EvidenceHub_backup_20261224` |
| 1.1 fix | Micro-benchmark 1 real batch (`efetch_000001`, 6,674 rows): options a/b/c | ≈07:00:03 | 07:03:37 | 3 m 34 s | a: 104.4 s; b: 58.1 s; c: 45.5 s |
| 1.1 fix | Diagnose bottleneck (PK, disk, `read_json`) | ≈07:04:00 | 07:05:14 | 1 m 14 s | `read_json` 0.079 s for 2,831 rows; option d applied |
| 1.1 fix | Silver + Bronze validation unit tests after bulk-insert & partial-validation fix | ≈07:06:25 | 07:06:40 | 15 s | 33 passed, 11 subtests |
| 1.2 | 5-batch pilot with partial validation (`pilot_5batch`) | 07:23:15 | 07:23:32 | 16.8 s wall (14.8 s elapsed) | 1,000 articles; writes 0.589 s/batch; projection 5–6 min |
| 2.1 pre | Added temp-file cleanup, schema-match, & mismatch-rollback tests; ran Silver+Bronze suites | 07:28:24 | 07:28:47 | 23 s | 79 passed, 34 subtests |
| 2.1 pre | Deleted `pilot_5batch` by exact name; recorded raw `manifest.json` SHA-256 | 07:29:03 | 07:29:05 | 2 s | `data/silver/pubmed/` empty |
| 2.1 | Full 266-batch Silver run (`20261220T054033Z_b4b2487608`) | 07:29:12 | 07:36:30 | 7 m 18 s (434.96 s elapsed) | 53,200 articles, 53,303 topic links, 8,000 sample PMIDs; peak RAM 511 MB |
| 2.2 | Read-only verification of `sample_manifest.json` vs `silver.duckdb` | 08:01:58 | 08:02:34 | 36 s | 8,000 unique PMIDs, 237 HBB, 884 TP53, 8,079 links, SHA-256 verified |
| 2.3 | Sampler determinism (2× default seed, 1× alt seed) & 12-table row check | 09:24:23 | 09:24:25 | 2.34 s | Same seed identical; alt seed differs; 0 empty tables |
| 3.1 | Idempotency rerun (before digests → 2nd full Silver pass → after digests) | 18:15:33 | 18:25:24 | 9 m 51 s (529.14 s rerun) | All 12 table row counts & SHA-256 digests identical; `sample_manifest.json` identical |
| 4.1 | Update `docs/runbook_metrics.md` with Steps 0.1–3.1 metrics & commands | 18:34:51 | 18:35:01 | 10 s | 11,488 B; zero secrets |
| 5.1 | Full backend test suite + `git diff --check` | 18:41:07 | 18:41:30 | 23 s | 109 passed, 42 subtests (5.96 s); `test_pubmed_acquisition.py` passed as-is; flagged EOF blank line in `.gitignore` |
| 6.1a | Read-only `.gitignore` audit & proposed diff | 18:44:13 | 18:44:14 | 1 s | Identified `backend/app/schemas` exclusion & missing `data/reports/`, `data/quarantine/`, `*.duckdb`, `*.parquet`, `backend/scratch/` |
| 6.1b | Apply `.gitignore` edits & verify `git diff --check` | 18:46:32 | 18:46:43 | 11 s | `git diff --check` exit code 0; `data/` & `backend/scratch/` ignored; `backend/app/schemas/` visible |
| 6.2 | Safety scan (sizes, working tree & full Git history patterns, `git ls-files`) | 18:48:19 | 18:49:29 | 1 m 10 s | 0 files > 1 MB (max 185.6 KB); 0 forbidden tracked files; 0 real secrets/PATs/personal emails (AC-14 clear) |
| 6.3 | Keep `Roadmap.md` git-ignored; update Phases 2.1–2.3 & 3.1–3.4 tracker | 18:53:17 | 18:53:49 | 32 s | 11/21 milestones verified locally; `Roadmap.md` confirmed git-ignored |
| 6.4a | Read-only branch & 6-commit grouping proposal (45 non-frontend files) | 18:56:19 | 18:56:20 | 1 s | All 45 Day 1 files accounted for; `frontend/` excluded |
| 6.4b | Create branch `other2` from `main` & commit 6 verified groups | 19:05:23 | 19:05:45 | ≈22 s | All 6 grouped commits passed `git diff --cached --check`; `data/raw/pubmed/` unchanged |

---

## 2. Bottleneck Diagnosis & Bulk-Insert Fix

DuckDB's Python parameter binding (`executemany` and parameterized multi-row `VALUES`) incurs heavy per-value binding overhead in Python 3.14 / DuckDB 1.5.6:

| Option Tested on Real Batch `efetch_000001` (6,674 rows) | Time (s) | Notes |
|---|---:|---|
| (a) `executemany` in autocommit | 104.399 | Per-row commits roughly doubled total time |
| (b) `executemany` inside one transaction | 58.074 | Still ~58× slower than 1 s/batch target |
| (c) Multi-row `VALUES` (chunk size 250) inside one transaction | 45.476 | In-memory table without PK still took 18.623 s for 2,831 rows |
| (d) **Chunked temp JSONL (`chunk_size=250`) + DuckDB `read_json` (applied)** | **0.079** (2,831 MeSH rows) / **0.589** (full 9-table batch in pilot) | Pure stdlib + DuckDB, zero new dependencies; temp files deleted in `finally` block |

- **5-batch pilot (Step 1.2) per-batch averages:** `read_xml` 0.001 s, `xml_parsing` 0.239 s, `normalization` 0.107 s, `quality_rules` 0.024 s, `duckdb_writes` 0.589 s, `bronze_validation` 0.121 s; fixed costs `inventory` 4.108 s, `manifest_topic_map` 0.432 s; peak RAM 125.0 MB.
- **Full-run batch loop (Step 2.1):** averaged **1.13 s/batch** across 266 batches (`0.71–0.96 s/batch` for batches 1–70, `~0.98 s/batch` for 100–150, brief spikes up to `2.06 s/batch` in batches 150–210, settling near `1.20 s/batch` at completion).

---

## 3. Full Run (Step 2.1) & Idempotency Rerun (Step 3.1) Resource Metrics

| Run | Wall Time | Pipeline Elapsed | Bronze Validation | Inventory | Peak Working Set (RAM) | `silver.duckdb` Size |
|---|---|---|---|---|---|---|
| Full Run 1 (Step 2.1) | 437.0 s (7 m 18 s) | 434.96 s | 103.31 s (266/266 valid) | 4.78 s | 535,842,816 B (~511 MB) | 432,812,032 B (~412.8 MB) |
| Idempotent Rerun (Step 3.1) | 591.2 s (9 m 51 s)* | 529.14 s | 52.47 s (266/266 valid) | 3.12 s | 939,692,032 B (~896 MB) | 1,179,660,288 B (~1.10 GiB) |

*\*Step 3.1 wall time includes `32.23 s` before-digests and `27.42 s` after-digests in the same process.*

**Disk growth note:** On the in-place rerun, `silver.duckdb` grew from ~413 MB to ~1.10 GiB because deleting and re-inserting all ~1.9M rows inside a single DuckDB transaction retains uncompacted MVCC/free pages until checkpoint/reclaim. Data content is identical (see Section 5), and `data/silver/` is git-ignored.

---

## 4. Expected vs. Actual Silver Counts (Step 2.1)

| Metric | Expected | Actual | Match |
|---|---:|---:|---|
| Bronze batches validated / quarantined | 266 / 0 | 266 / 0 (`status=passed`) | Yes |
| `articles` / `distinct_pmids` | 53,200 / 53,200 | 53,200 / 53,200 | Yes |
| `parse_errors` | 0 | 0 | Yes |
| `article_topics` / PMIDs in 2+ topics / orphans | 53,303 / 103 / 0 | 53,303 / 103 / 0 | Yes |
| Per-topic distinct PMIDs (`brca1` / `cftr` / `egfr` / `hbb` / `tp53`) | 16,526 / 13,411 / 22,212 / 237 / 917 | 16,526 / 13,411 / 22,212 / 237 / 917 | Yes |
| `abstract_status` (`present` / `missing` / `empty`) | 50,847 / 2,353 / 0 | 50,847 / 2,353 / 0 | Yes |
| Abstract-bearing `hbb` / `tp53` | 237 / 884 | 237 / 884 *(brca1 15,866; cftr 12,822; egfr 21,139)* | Yes |
| Missing publication dates vs manifest | 0 vs 0 | 0 vs 0 | Yes |
| Distinct MeSH descriptors / `article_mesh_terms` rows | — | 10,491 / 597,817 | — |
| `quality_results` (`valid` + `flagged` = total) | Reconciles to 53,200 | 50,089 + 3,111 = 53,200 | Yes |

**Per-rule quality outcomes (`quality_rule_results` = 372,400 rows; `quality_issues` = 3,139 rows):**
- `title_present`: 53,200 pass / 0 fail
- `abstract_status_consistent`: 53,200 pass / 0 fail
- `abstract_text_eligible`: 50,847 pass / 2,353 fail (`abstract` category)
- `publication_date_parseable`: 52,426 pass / 774 fail (`publication_date` category)
- `publication_year_in_range`: 53,188 pass / 12 fail (`publication_date` category)
- `mesh_descriptors_identified`: 53,200 pass / 0 fail
- `topic_associated`: 53,200 pass / 0 fail

**Date precision breakdown & known edge cases (preserved unmodified):**
- `day`: 40,942 · `month`: 9,767 · `year`: 1,587 · `invalid`: 774 · `season`: 107 · `range`: 23.
- **774 `invalid` dates:** PubMed `journal_pub_date` month-ranges such as `1996 Sep-Oct`, `1992 Jul-Aug`, `1994 Jan-Feb` — preserved raw and flagged by `publication_date_parseable`.
- **12 out-of-range years:** All are publication year `2027` (ahead-of-print journal issues relative to 2026) — preserved raw and flagged by `publication_year_in_range`.

---

## 5. Sampler Verification & 12-Table Idempotency Digests (Steps 2.2, 2.3, 3.1)

### Deterministic Embedding Sample (`sample_manifest.json`)
- **Sample ID:** `20261220T054033Z_b4b2487608-sample-8000-evidencehub-ec27-09-v1`
- **Selection rule:** `sha256-seed-pmid-equal-topic-strata-v1`
- **Unique PMIDs:** 8,000 (all 8,000 `text_use_eligible=true`, 0 missing/empty abstracts)
- **Mandatory inclusion:** 237/237 `hbb` + 884/884 `tp53` (`HBB ∩ TP53` = 0; union = 1,121)
- **Stratum quotas (remaining 6,879 ÷ 3 = 2,293 each):** `brca1`: 2,293 (11 skipped), `cftr`: 2,293 (1 skipped), `egfr`: 2,293 (0 skipped)
- **Preserved topic membership (`article_topics` join = 8,079 links; 79 multi-topic PMIDs):** `brca1`: 2,362 · `cftr`: 2,295 · `egfr`: 2,301 · `hbb`: 237 · `tp53`: 884
- **Determinism checksums:**
  - Default seed (`evidencehub-ec27-09-v1`, Run 1 & Run 2): `b491cc025f36805984c0075008c65d65f72ed56a5ff32e028a2d047b6879be96` (exact match to `sample_manifest.json`)
  - Alternate seed (`evidencehub-ec27-09-alt`): `fa2c11f853c716deebe4468aeef1987d0c3d12ceac7ae20b0ae912ebf1f5f558` (8,000 PMIDs, 237 HBB, 884 TP53, 2,167 PMID overlap with default)
  - `sample_manifest.json` file SHA-256 (before & after Step 3.1 rerun): `b41bbba79e522e7b187a81342455ee05dee37bdba243e1313d4a3db2dffd961f`

### 12-Table Idempotency Digests (Before vs. After Step 3.1 Rerun — All Identical)

| Table | Row Count | Content Digest (`table_digests()`, SHA-256) |
|---|---:|---|
| `silver_run_summary` | 1 | `036979665d2b24434bcaf28c2546c573185648c3fa1a9e0417076aa7be16a5f9` |
| `articles` | 53,200 | `7271ab2b80283346bb39549a1a19101f353639daaa42d332515e74ff2dff0d31` |
| `article_dates` | 89,120 | `02d201075f93641d05af0ae906db7a82dd22f8c063eed43eff08dae17faef355` |
| `article_authors` | 460,124 | `b4e3c5353a0004f4cb3d332aa1b60ce4b39440be09a91c4dfd46dc947d5f15c6` |
| `article_abstract_sections` | 109,464 | `7689c18c17ad22ee07e14967a349e01451acbee6bd76f6a245ade90007c66604` |
| `article_publication_types` | 104,563 | `a6de7cfaa0e4ee98060a56aaca0f1b1cfd2117f7f448fe09b825d95544cb60dd` |
| `article_topics` | 53,303 | `e1411ec418183201e1d21154eb5eaeb33a28905f98fbf485cf35d668d87d1a41` |
| `article_mesh_terms` | 597,817 | `1cff6389318d6bc42828337d3562b6d43dd6793a4310e29589340c7a78824ebf` |
| `quality_results` | 53,200 | `0339e5fb4e412693e674e4c79d2c7bd62a12274d507f6937d18fbcd839039fd6` |
| `quality_rule_results` | 372,400 | `99317ff3b3a898d31ad80bc5f4937c5c4d6972096f7e8b6907338ab8ef5ce705` |
| `quality_issues` | 3,139 | `d51af05840c06639d7ab7b27e686cf089d68e153648e40fd83bacf19bd89ce00` |
| `embedding_sample_pmids` | 8,000 | `9b0f0ba434249de98bee297435f443403407413a8140e511cc63c7ac3ccc04d2` |

---

## 6. Reproducible CLI Commands

```powershell
# 5-batch pilot with partial validation (run from backend/)
.\.venv\Scripts\python.exe -m data_engineering.silver.pipeline `
  ..\data\raw\pubmed\runs\20261220T054033Z_b4b2487608 `
  --output-dir ..\data\silver\pubmed\pilot_5batch `
  --limit-batches 5 --skip-snapshot-count-check

# Full 266-batch Silver run and idempotent rerun (run from backend/)
.\.venv\Scripts\python.exe -m data_engineering.silver.pipeline `
  ..\data\raw\pubmed\runs\20261220T054033Z_b4b2487608 `
  --output-dir ..\data\silver\pubmed\20261220T054033Z_b4b2487608

# Silver + Bronze unit tests (run from backend/)
.\.venv\Scripts\python.exe -m pytest `
  tests\test_silver_pipeline.py tests\test_silver.py `
  tests\test_pubmed_parser.py tests\test_pubmed_normalization.py `
  tests\test_bronze_validation.py tests\test_bronze_inventory.py `
  tests\test_bronze_ledger.py tests\test_bronze_upload.py -q
```

---

## 7. Day 2: Gold Layer, Alembic Migration & PostgreSQL Serving Load (`FR-M03`, `AC-02`)

### Day 2 Step Time Log (`2026-12-24` – `2026-12-25`, UTC)

| Step | Description | UTC Start | UTC End | Duration | Result |
|---|---|---|---|---|---|
| 0.1 | Read-only audit of PG 18.7, Alembic, models, and Silver DuckDB | 19:14:06 | 19:14:18 | 11.81 s | PG 18.7 connected; `pgvector` absent on native Windows PG; Silver readable (`53,200` articles) |
| 1.1 | Author `docs/gold_contract.md` and `backend/data_engineering/gold/` | 19:18:10 | 19:18:22 | 12 s | `ATTACH ... (READ_ONLY)` DuckDB Gold pipeline; `py_compile` exit 0 |
| 1.2 | Run Gold pipeline on full run `20261220T054033Z_b4b2487608` | 19:22:28 | 19:22:36 | 8.46 s wall (3.73 s elapsed) | `gold.duckdb` 115.3 MB; 53,200 articles, 8,000 sampled, 175 trends, 18,961 MeSH freq, 7 DQ rules |
| 2.1 | Add SQLAlchemy models & Alembic migration `d2f8a4b1c9e0` | 19:25:33 | 19:26:55 | 1 m 22 s | Conditional `pgvector` (`vector(384)` vs `DOUBLE PRECISION[]`), `UNIQUE NULLS NOT DISTINCT` on `topic_year_trends` |
| 2.2 | Run `alembic upgrade head` & verify live PG 18.7 catalog | 19:29:22 | 19:29:28 | 5.88 s | Revision `d2f8a4b1c9e0`; 14 public tables, `article_search_view`, 10/10 new indexes |
| 3.1 | Implement `backend/data_engineering/gold/pg_loader.py` | 19:33:12 | 19:34:18 | 1 m 06 s | `psycopg` v3 `COPY` staging + `ON CONFLICT DO UPDATE` + `TEST-*` cleanup |
| 3.2 | Run `pg_loader.py` twice back-to-back (idempotency check) | 19:36:43 | 19:37:10 | 26.91 s wall | Run 1: 11.64 s; Run 2: 12.08 s; 100% identical counts, 0 duplicates |
| 4.1 | AC-02 read-only SQL spot checks on PostgreSQL (3 filters) | 19:40:21 | 19:40:24 | 3.11 s | **0 difference** across all 3 filters (`brca1` 2020–2024, `egfr` 2023, `hbb` all years) |
| 5.1 | Add `tests/test_gold_pipeline.py`; run full suite & `git diff --check` | 19:42:15 | 19:42:38 | 23 s | **114 passed, 42 subtests passed** (9.42 s); `git diff --check` exit 0 |

### Gold DuckDB Outputs (`data/gold/pubmed/20261220T054033Z_b4b2487608/gold.duckdb`)

- **File size:** 120,860,672 bytes (~115.3 MB) · **Elapsed:** 3.727 s
- `article_search_view`: **53,200** rows / **53,200** distinct PMIDs (**8,000** with `in_embedding_sample = true`: **237** `hbb`, **884** `tp53`)
- `topic_year_trends`: **175** rows, `SUM(article_count)` = **53,303** (`brca1`: 16,526; `cftr`: 13,411; `egfr`: 22,212; `hbb`: 237; `tp53`: 917); includes **3** `publication_year IS NULL` rows (33 links) and **3** `publication_year = 2027` rows (12 links)
- `mesh_term_frequency`: **18,961** rows (**10,491** distinct descriptors — exact match to Silver)
- `data_quality_results`: **7** rules persisted, each reconciling `passed_count + failed_count = 53,200`

### PostgreSQL Idempotent Load (Step 3.2: Run 1 vs. Run 2)

| PostgreSQL Table / Check | Expected | After Run 1 (11.635 s) | After Run 2 (12.083 s) | Match |
|---|---:|---:|---:|---|
| `topics` | 5 | 5 | 5 | Identical |
| `articles` *(0 `TEST-*` remaining)* | 53,200 | 53,200 | 53,200 | Identical |
| `articles WHERE in_embedding_sample = true` | 8,000 | 8,000 | 8,000 | Identical |
| `mesh_terms` *(0 `TEST-MESH-*` remaining)* | 10,491 | 10,491 | 10,491 | Identical |
| `article_topics` | 53,303 | 53,303 | 53,303 | Identical |
| `topic_year_trends` *(incl. 3 `NULL`-year rows)* | 175 | 175 | 175 | Identical |
| `mesh_term_frequency` | 18,961 | 18,961 | 18,961 | Identical |
| `data_quality_results` | 7 | 7 | 7 | Identical |
| `users` *(unchanged)* | 2 | 2 | 2 | Identical |
| `article_search_view` *(SQL view)* | 53,200 | 53,200 | 53,200 | Identical |

Synthetic cleanup removed `6` `TEST-*` articles and `3` `TEST-MESH-*` rows on Run 1 (`0` on Run 2; `0` `dossier_citations` affected).

### AC-02 Spot-Check Results (Step 4.1 — 0 Difference Across All 3 Filters)

| Filter | Gold `topic_year_trends` | Raw SQL `COUNT(DISTINCT pmid)` | Difference | Result |
|---|---:|---:|---:|---|
| Filter 1: `brca1`, `publication_year BETWEEN 2020 AND 2024` | 4,002 | 4,002 | 0 | Pass |
| — per-year (`2020 / 2021 / 2022 / 2023 / 2024`) | `799 / 813 / 821 / 775 / 794` | `799 / 813 / 821 / 775 / 794` | 0 each | Pass |
| Filter 2: `egfr`, `publication_year = 2023` | 1,429 | 1,429 | 0 | Pass |
| Filter 3: `hbb`, all years (incl. `NULL`) | 237 | 237 | 0 | Pass |

```sql
-- AC-02 Spot-Check Pattern (run directly against PostgreSQL)
SELECT COALESCE(SUM(article_count), 0) FROM topic_year_trends
WHERE topic_slug = 'brca1' AND publication_year BETWEEN 2020 AND 2024;

SELECT COUNT(DISTINCT a.pmid)
FROM articles a
JOIN article_topics at2 ON at2.article_id = a.id
JOIN topics t ON t.id = at2.topic_id
WHERE lower(t.gene_name) = 'brca1' AND a.publication_year BETWEEN 2020 AND 2024;
```

### Day 2 Reproducible CLI Commands

```powershell
# Build Gold DuckDB from read-only Silver (run from backend/)
.\.venv\Scripts\python.exe -m data_engineering.gold.pipeline `
  ..\data\silver\pubmed\20261220T054033Z_b4b2487608\silver.duckdb

# Apply Alembic migration (run from backend/)
.\.venv\Scripts\alembic.exe upgrade head

# Load Silver & Gold idempotently into PostgreSQL (run from backend/)
.\.venv\Scripts\python.exe -m data_engineering.gold.pg_loader `
  ..\data\silver\pubmed\20261220T054033Z_b4b2487608\silver.duckdb `
  ..\data\gold\pubmed\20261220T054033Z_b4b2487608\gold.duckdb

# Run full backend test suite (run from backend/)
.\.venv\Scripts\python.exe -m pytest tests -q --tb=short
```

---

## 8. Day 3: Backend API, JWT Auth/RBAC & Observability (`AC-10`, `AC-11`)

### Day 3 Step Time Log (`2026-12-25`, UTC)

| Step | Description | UTC Start | UTC End | Duration | Result |
|---|---|---|---|---|---|
| 0.1 | Read-only audit of `frontend_api_contract.md`, venv packages, routers & PG `users` | 07:55:37 | 07:55:41 | 4.26 s | Branch `other`; 2 active PG users (`user`, `approver`); identified 3 missing packages |
| 1.1 | Install `PyJWT`, `python-multipart`, `httpx`; implement JWT auth, RBAC, JSON logging & error handlers | 08:04:09 | 08:05:22 | 1 m 13 s | `PyJWT==2.15.1`, `python-multipart==0.0.37`, `httpx==0.29.0`; 12 OpenAPI paths; `401` + `X-Request-ID` verified |
| 2.1 | Implement topics, trends, MeSH, articles, and quality-checks services/schemas/routers | 08:13:01 | 08:13:25 | 24 s | 17 OpenAPI paths; smoke-checked `5` topics, `53,200` articles (`8,000` sampled), `7` DQ rules, `brca1` 2020–2024 = `4,002` (`23` unknown), `egfr` 2023 = `1,429`, `hbb` = `237` |
| 3.1 | Implement dossier workflow (`draft`, list, detail, `PATCH`, `approve`, `reject`, `audit`) | 08:15:51 | 08:16:54 | 1 m 03 s | 23 OpenAPI paths; zero-write smoke verified `401` unauth & `403` for standard `user` on approve/reject |
| 4.1 | Add `tests/test_api_day3.py` (savepoint rollback); run full backend suite & `git diff --check` | 08:18:52 | 08:19:27 | 35 s | **118 passed, 0 failed, 42 subtests** (14.79 s); live PG before == after; `git diff --check` exit 0 |
| 4.2 | Append Day 3 metrics to `docs/runbook_metrics.md` & verify Day 3 commit proposal | 08:21:15 | — | — | Logged on branch `other` |

### Installed Dependencies (Day 3)

- `PyJWT==2.15.1` (JWT encoding/decoding)
- `python-multipart==0.0.37` (FastAPI `OAuth2PasswordRequestForm`)
- `httpx==0.29.0` (FastAPI `TestClient`)

### Complete OpenAPI Inventory (`23` Paths — `AC-10`)

- **Health (`5`):** `GET /`, `GET /health`, `GET /api/v1/health`, `GET /api/v1/database/health`, `GET /api/v1/database/session-health`
- **Auth (`4`):** `POST /api/v1/auth/token`, `POST /api/v1/auth/login`, `GET /api/v1/me`, `GET /api/v1/auth/me`
- **Topics, Trends & MeSH (`4`):** `GET /api/v1/topics`, `GET /api/v1/topics/{topic_id}`, `GET /api/v1/topics/{topic_id}/trends`, `GET /api/v1/topics/{topic_id}/mesh`
- **Articles (`2`):** `GET /api/v1/articles`, `GET /api/v1/articles/{pmid}`
- **Quality Checks (`2`):** `GET /api/v1/quality`, `GET /api/v1/quality-checks`
- **Dossiers & Audit (`6`):** `POST /api/v1/dossiers/draft`, `GET /api/v1/dossiers`, `GET /api/v1/dossiers/{dossier_id}`, `PATCH /api/v1/dossiers/{dossier_id}`, `POST /api/v1/dossiers/{dossier_id}/approve`, `POST /api/v1/dossiers/{dossier_id}/reject`, `GET /api/v1/dossiers/{dossier_id}/audit` *(7 operations across 6 paths)*

### Verification Summary (`AC-10`, `AC-11`, Tests)

- **`AC-10` (OpenAPI & Observability):** `GET /docs` returns `200`; `GET /openapi.json` returns all `23` paths with Pydantic schemas; every response includes `X-Request-ID`; error responses (`401`, `403`, `404`, `422`, `500`) return consistent `{ detail, error_code, request_id }` JSON; stdout logs emit structured JSON (`timestamp`, `level`, `logger`, `message`, `request_id`, `method`, `path`, `status`, `duration_ms`).
- **`AC-11` (Auth & Server-Side RBAC):** Unauthenticated calls to all protected endpoints return `401` (`WWW-Authenticate: Bearer`); invalid/expired JWTs return `401`; standard `user` calling `POST /api/v1/dossiers/{id}/approve` or `/reject` returns `403`; finalized dossiers (`approved`/`rejected`) reject further `PATCH`/`approve`/`reject` with `409`.
- **Automated Tests:** **118 passed, 0 failed, 0 skipped, 42 subtests passed** in `14.79 s`.
- **CI Note for Day 7:** `backend/tests/test_api_day3.py` runs against the configured PostgreSQL database inside an outer transaction (`join_transaction_mode="create_savepoint"`) rolled back in `tearDown` (verified 0 persistent rows written to `users`, `dossiers`, `dossier_citations`, `audit_log`, `agent_runs`). In Day 7 GitHub Actions CI, provide a PostgreSQL service container seeded with schema + sample data before running `pytest`.
