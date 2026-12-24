# Bronze storage and lineage contract

## Purpose and source of truth

Bronze is the immutable landing area for the **full** PubMed acquisition run.
It contains the original EFetch XML batches, acquisition manifest, PMID-to-topic
map, and acquisition summary. The deterministic embedding sample described in
[ADR-001](adr/ADR-001-data-volume-policy.md) is a downstream selection and must
not filter or replace Bronze.

The local fallback mirrors the run-relative layout used by a Unity Catalog
Volume:

```text
data/raw/pubmed/runs/<run_id>/
├── manifest.json
├── pmid_topics.jsonl
├── acquisition_summary.md
└── batches/
    └── efetch_NNNNNN.xml
```

In Databricks the matching path is:

```text
/Volumes/<catalog>/<schema>/<volume>/runs/<run_id>/
├── manifest.json
├── <pmid_topics_file from manifest>
├── acquisition_summary.md
└── batches/efetch_NNNNNN.xml
```

`<catalog>`, `<schema>`, and `<volume>` are deployment configuration values;
they are not fixed in source code or in this contract. The local run directory
is the value of `<project data root>/runs/<run_id>`.

## Immutability

- Never edit or overwrite an acquired run. A new PubMed acquisition is stored
  under a new `run_id`.
- Before any future publisher writes to an existing run folder, it must call
  `assert_existing_run_is_identical`. The helper refuses an existing folder
  unless its manifest, topic map, summary, batch inventory, file set, sizes,
  statuses, and checksums match the expected inventory. A missing or extra file
  also makes the check fail.
- `build_inventory` and `verify_inventory` are read-only. They stream one XML
  batch at a time to calculate SHA-256 and byte count; they do not parse or
  rewrite XML.
- The acquisition manifest does not declare a checksum for
  `acquisition_summary.md`; the in-memory inventory therefore captures its
  checksum as a comparison baseline when verifying or publishing a run.

The guard is a precondition for a future upload/copy operation; this milestone
does not implement a publisher or modify any source acquisition files.

## Uploading a run with the Databricks CLI

`backend/data_engineering/bronze/upload.py` uploads the manifest, topic map,
acquisition summary, and raw XML files using `databricks fs` commands. The
non-secret target configuration is in
`backend/data_engineering/bronze/databricks_upload_config.json`. Databricks
authentication remains in the CLI's normal profile/environment configuration;
the uploader does not read or print tokens.

From `backend/`, run the three-batch rehearsal first, then the full upload:

```powershell
.\.venv\Scripts\python.exe -m data_engineering.bronze.upload --limit-batches 3
.\.venv\Scripts\python.exe -m data_engineering.bronze.upload
```

An optional CLI profile can be selected with `--profile <profile-name>` (or
`DATABRICKS_CONFIG_PROFILE`). Existing remote files with the expected size are
not uploaded again, but are still streamed through the CLI to verify byte
count and SHA-256. A size conflict or checksum mismatch stops the upload;
existing files are never overwritten.

To resume an interrupted upload from a known manifest batch, pass
`--start-batch efetch_NNNNNN`. The named batch and all following batches are
selected; earlier batches are not checked by that invocation. Sidecar files
are still included and verified, so use this option only after confirming the
earlier batches are already present and verified.

## Lineage from Silver to the original evidence

Every later Silver article row must retain:

| Silver field | Meaning |
|---|---|
| `pmid` | PubMed identifier represented by the row |
| `source_run_id` | Immutable acquisition run containing the source record |
| `source_batch_id` | EFetch batch from which the record was parsed |

To trace a Silver row, use `source_run_id` to locate the run, then
`source_batch_id` to find the corresponding row in that run's inventory. That
row supplies `relative_path` and the expected SHA-256. Recompute the file hash
to verify the XML, then locate the `<PMID>` matching the row's `pmid` within
that batch. The inventory module intentionally does not do this final XML
lookup: the existing acquisition manifest records batch counts and checksums,
not the PMID list for each batch. The Silver parser is responsible for
identifying a record's batch while it parses the XML and persisting these
lineage fields.

The acquisition `pmid_topics.jsonl` maps each unique PMID to all topic keys it
matched. It preserves topic relationships but does not contain batch IDs.

## Inventory schema

`build_inventory(run_dir)` returns typed Python dataclasses and reads the
acquisition manifest. SHA-256 and byte counts are computed by streaming the
files, one at a time. XML contents are not loaded into memory or converted.

### Batch inventory record

| Field | Type | Source / meaning |
|---|---|---|
| `run_id` | `str` | Parent acquisition run |
| `batch_id` | `str` | Manifest batch identifier, e.g. `efetch_000001` |
| `relative_path` | `str` | Manifest path relative to the run folder |
| `sha256` | `str \| None` | Streamed file checksum; `None` when missing |
| `bytes` | `int \| None` | Streamed byte count; `None` when missing |
| `requested_pmid_count` | `int` | Manifest `requested_pmids` count |
| `returned_pmid_count` | `int` | Manifest `returned_pmids` count |
| `missing_pmid_count` | `int` | Manifest `missing_pmids` count |
| `status` | `str` | Manifest batch status |
| `resolved` | `bool` | Whether the manifest marks the batch resolved |

The acquisition manifest stores per-batch requested, returned, and missing
PMID lists. Inventory verification reconciles the union of returned batch
PMIDs with the unique PMID-topic map and can identify the source batch for a
PMID without parsing the XML.

### Run inventory record

| Field | Type | Source / meaning |
|---|---|---|
| `run_id` | `str` | Manifest run ID |
| `configuration_fingerprint` | `str` | Manifest query/configuration fingerprint |
| `pmid_topics_file` | `str` | Topic-map filename from the manifest |
| `pmid_topics_sha256` | `str \| None` | Streamed topic-map checksum |
| `unique_pmids` | `int` | Manifest unique PMID count |
| `records_with_abstracts` | `int` | Manifest non-empty abstract count |
| `source_manifest_sha256` | `str \| None` | Streamed source manifest checksum |
| `acquisition_summary_sha256` | `str \| None` | Streamed summary checksum, used to guard an existing run folder |

`verify_inventory(run_dir, inventory)` recomputes file checksums and sizes,
checks the topic-map PMID set against the returned PMID lists and manifest
counts, checks batch completion/resolution and run completion, and reports
missing, extra, or changed files. It does not claim that XML is well-formed or
inspect abstract availability; those are downstream parsing/quality-validation
responsibilities.

## Bronze validation and quarantine reporting

From `backend/`, validate a local run and write a report outside the immutable
raw run directory:

```powershell
.\.venv\Scripts\python.exe -m data_engineering.bronze.validation `
  ..\data\raw\pubmed\runs\<run_id>
```

Reports are written under
`data/reports/bronze_validation/<run_id>/validation_<UTC timestamp>.json`.
Override the report root with `--report-root` when running the validator.
Run-level inventory failures fail the run; failed individual batches are
marked `quarantined`, while other valid batches remain distinguishable in the
report. Quarantine is logical only: the validator never moves, deletes, or
rewrites a raw input. It checks inventory consistency and checksums, validates
each eligible XML batch, and compares its XML record count and PMID set with
the manifest. Only one XML batch is read into memory at a time.

## Bronze run and batch ledger

The configured Delta tables are
`<catalog>.<schema>.bronze_run_inventory` (one row per run) and
`<catalog>.<schema>.bronze_batch_inventory` (one row per run and batch).
Their names and the receipt directory are set in
`backend/data_engineering/bronze/databricks_upload_config.json`.
`backend/data_engineering/bronze/ledger.py` contains the pure registration
planner shared by the Databricks notebook and the optional local DuckDB
fallback. A batch is eligible only when its Volume file exists at the
manifest-declared path with the expected byte size and the local uploader's
receipt confirms SHA-256 verification. Run sidecars must also be present and
verified, and run totals must reconcile before a run row is produced.

After uploading a run, the uploader can perform read-only remote verification
and save its receipt outside the immutable raw tree:

```powershell
.\.venv\Scripts\python.exe -m data_engineering.bronze.upload `
  --verify-only `
  --verification-receipt ..\data\reports\bronze_upload\<run_id>\upload_verification.json
```

The receipt must then be copied to
`/Volumes/<catalog>/<schema>/<volume>/registration_receipts/<run_id>/upload_verification.json`.
That copy is a Databricks Volume write. The notebook
`pipelines/databricks/register_bronze_ledger.py` reads the Volume manifest,
file listings, and receipt, reports preflight counts, and aborts before any
table write if the plan is incomplete or inconsistent. On an approved run, it
creates the two Delta tables if absent and uses `MERGE` keyed by `run_id` and
`(run_id, batch_id)`; reruns reconcile the selected run without duplicating
rows. Do not execute it until the exact table writes and execution method have
been approved.

The local fallback uses the same planner and writes the two ledger tables to a
DuckDB database. Its dependency is listed in `backend/requirements.txt`.

## XML storage decision

Keep the original PubMed XML as raw files in the Volume (or the matching local
run directory). Do not convert or overwrite raw XML as Parquet or Delta. See
[ADR-002](adr/ADR-002-bronze-raw-xml-storage.md) for alternatives and trade-offs.
