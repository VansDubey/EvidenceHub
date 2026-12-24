# Databricks notebook source

# COMMAND ----------
# MAGIC %run /Workspace/Shared/EvidenceHub/backend/data_engineering/bronze/ledger.py

# COMMAND ----------
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path

dbutils.widgets.text("run_id", "20261220T054033Z_b4b2487608")
run_id = dbutils.widgets.get("run_id")

notebook_path = (
    dbutils.notebook.entry_point.getDbutils()
    .notebook()
    .getContext()
    .notebookPath()
    .get()
)
repo_marker = "/pipelines/databricks/"
if repo_marker not in notebook_path:
    raise ValueError("Run this notebook from the EvidenceHub Databricks Repo.")
repo_path = notebook_path.split(repo_marker, 1)[0]
repo_local_path = (
    repo_path if repo_path.startswith("/Workspace/") else f"/Workspace{repo_path}"
)
from pyspark.sql.types import (
    BooleanType,
    LongType,
    StringType,
    StructField,
    StructType,
    TimestampType,
)

config_path = (
    Path(repo_local_path)
    / "backend"
    / "data_engineering"
    / "bronze"
    / "databricks_upload_config.json"
)
config = load_ledger_config(config_path)
volume_root = f"/Volumes/{config.catalog}/{config.schema}/{config.volume}"
volume_run_path = f"{volume_root}/runs/{run_id}"
receipt_path = (
    f"{volume_root}/{config.registration_receipts_directory}/{run_id}"
    "/upload_verification.json"
)

# COMMAND ----------
manifest = json.loads(dbutils.fs.head(f"{volume_run_path}/manifest.json", 20_000_000))
receipt = json.loads(dbutils.fs.head(receipt_path, 2_000_000))


def volume_file_sizes(directory):
    sizes = {}
    for file_info in dbutils.fs.ls(directory):
        if not file_info.isDir():
            sizes[file_info.path] = file_info.size
    return sizes


volume_files = volume_file_sizes(volume_run_path)
volume_files.update(volume_file_sizes(f"{volume_run_path}/batches"))

receipt_by_path = {
    item["relative_path"]: item
    for item in receipt.get("files", [])
    if isinstance(item, dict) and isinstance(item.get("relative_path"), str)
}
manifest_receipt = receipt_by_path.get("manifest.json")
if manifest_receipt is None or manifest_receipt.get("sha256_verified") is not True:
    raise ValueError("The local uploader receipt does not verify manifest.json.")

counts = manifest["counts"]
run_record = {
    "run_id": manifest["run_id"],
    "status": manifest["status"],
    "configuration_fingerprint": manifest["configuration_fingerprint"],
    "pmid_topics_file": manifest["pmid_topics_file"],
    "pmid_topics_sha256": manifest["pmid_topics_sha256"],
    "unique_pmids": counts["unique_pmids"],
    "records_with_abstracts": counts["records_with_abstracts"],
    "source_manifest_sha256": manifest_receipt["sha256"],
}
batch_records = [
    {
        "run_id": manifest["run_id"],
        "batch_id": batch["batch_id"],
        "relative_path": batch["file"],
        "sha256": batch.get("sha256"),
        "bytes": batch.get("bytes"),
        "requested_pmid_count": len(batch["requested_pmids"]),
        "returned_pmid_count": len(batch["returned_pmids"]),
        "missing_pmid_count": len(batch["missing_pmids"]),
        "status": batch["status"],
        "resolved": batch["resolved"],
    }
    for batch in manifest["batches"]
]
plan = build_ledger_plan(
    run_record=run_record,
    batch_records=batch_records,
    volume_file_sizes=volume_files,
    upload_receipt=receipt,
    volume_run_path=volume_run_path,
    landed_at=datetime.now(timezone.utc).isoformat(),
)

print(
    json.dumps(
        {
            "run_id": plan.run_id,
            "registered": plan.registered_count,
            "missing": plan.missing_count,
            "mismatched": plan.mismatched_count,
            "unverified": plan.unverified_count,
            "issues": list(plan.issues),
        },
        indent=2,
        sort_keys=True,
    )
)
if (
    plan.run_row is None
    or plan.registered_count != len(plan.expected_batch_ids)
    or plan.missing_count
    or plan.mismatched_count
    or plan.unverified_count
    or plan.duplicate_input_count
):
    raise ValueError(
        "Bronze ledger preflight failed; no Delta tables or rows were written."
    )

# COMMAND ----------
run_table = (
    f"`{config.catalog}`.`{config.schema}`.`{config.run_inventory_table}`"
)
batch_table = (
    f"`{config.catalog}`.`{config.schema}`.`{config.batch_inventory_table}`"
)

spark.sql(
    f"""
    CREATE TABLE IF NOT EXISTS {run_table} (
      run_id STRING NOT NULL,
      configuration_fingerprint STRING NOT NULL,
      pmid_topics_file STRING NOT NULL,
      pmid_topics_sha256 STRING NOT NULL,
      unique_pmids BIGINT NOT NULL,
      records_with_abstracts BIGINT NOT NULL,
      source_manifest_sha256 STRING NOT NULL,
      batch_count BIGINT NOT NULL,
      landed_at TIMESTAMP NOT NULL
    ) USING DELTA
    """
)
spark.sql(
    f"""
    CREATE TABLE IF NOT EXISTS {batch_table} (
      run_id STRING NOT NULL,
      batch_id STRING NOT NULL,
      relative_path STRING NOT NULL,
      volume_path STRING NOT NULL,
      sha256 STRING NOT NULL,
      `bytes` BIGINT NOT NULL,
      requested_pmid_count BIGINT NOT NULL,
      returned_pmid_count BIGINT NOT NULL,
      missing_pmid_count BIGINT NOT NULL,
      status STRING NOT NULL,
      resolved BOOLEAN NOT NULL,
      landed_at TIMESTAMP NOT NULL
    ) USING DELTA
    """
)

# COMMAND ----------
run_schema = StructType(
    [
        StructField("run_id", StringType(), False),
        StructField("configuration_fingerprint", StringType(), False),
        StructField("pmid_topics_file", StringType(), False),
        StructField("pmid_topics_sha256", StringType(), False),
        StructField("unique_pmids", LongType(), False),
        StructField("records_with_abstracts", LongType(), False),
        StructField("source_manifest_sha256", StringType(), False),
        StructField("batch_count", LongType(), False),
        StructField("landed_at", TimestampType(), False),
    ]
)
batch_schema = StructType(
    [
        StructField("run_id", StringType(), False),
        StructField("batch_id", StringType(), False),
        StructField("relative_path", StringType(), False),
        StructField("volume_path", StringType(), False),
        StructField("sha256", StringType(), False),
        StructField("bytes", LongType(), False),
        StructField("requested_pmid_count", LongType(), False),
        StructField("returned_pmid_count", LongType(), False),
        StructField("missing_pmid_count", LongType(), False),
        StructField("status", StringType(), False),
        StructField("resolved", BooleanType(), False),
        StructField("landed_at", TimestampType(), False),
    ]
)


def spark_timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(
        tzinfo=None
    )


run_rows = (
    [
        tuple(
            spark_timestamp(value) if key == "landed_at" else value
            for key, value in asdict(plan.run_row).items()
        )
    ]
    if plan.run_row is not None
    else []
)
batch_rows = [
    tuple(
        spark_timestamp(value) if key == "landed_at" else value
        for key, value in asdict(row).items()
    )
    for row in plan.batch_rows
]
spark.createDataFrame(run_rows, run_schema).createOrReplaceTempView(
    "bronze_run_inventory_source"
)
spark.createDataFrame(batch_rows, batch_schema).createOrReplaceTempView(
    "bronze_batch_inventory_source"
)

# COMMAND ----------
def inventory_counts():
    batch_metrics = spark.sql(
        f"""
        SELECT COUNT(*), COUNT(DISTINCT batch_id), SUM(`bytes`)
        FROM {batch_table}
        """
    ).first()
    run_count = spark.sql(
        f"SELECT COUNT(*) FROM {run_table}"
    ).first()[0]
    return {
        "run_rows": run_count,
        "batch_rows": batch_metrics[0],
        "distinct_batch_ids": batch_metrics[1],
        "total_bytes": batch_metrics[2],
    }


before_counts = inventory_counts()
escaped_run_id = plan.run_id.replace("'", "''")
spark.sql(
    f"""
    MERGE INTO {batch_table} AS target
    USING bronze_batch_inventory_source AS source
    ON target.run_id = source.run_id AND target.batch_id = source.batch_id
    WHEN MATCHED THEN UPDATE SET *
    WHEN NOT MATCHED THEN INSERT *
    WHEN NOT MATCHED BY SOURCE AND target.run_id = '{escaped_run_id}' THEN DELETE
    """
)
spark.sql(
    f"""
    MERGE INTO {run_table} AS target
    USING bronze_run_inventory_source AS source
    ON target.run_id = source.run_id
    WHEN MATCHED THEN UPDATE SET *
    WHEN NOT MATCHED THEN INSERT *
    WHEN NOT MATCHED BY SOURCE AND target.run_id = '{escaped_run_id}' THEN DELETE
    """
)
after_counts = inventory_counts()
result = {
    "run_id": plan.run_id,
    "registered": plan.registered_count,
    "missing": plan.missing_count,
    "mismatched": plan.mismatched_count,
    "unverified": plan.unverified_count,
    "before": before_counts,
    "after": after_counts,
}
dbutils.notebook.exit(json.dumps(result, sort_keys=True))
