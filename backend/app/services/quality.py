from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import DataQualityResult
from ..schemas.quality import QualityCheckResponse, QualityListResponse


def list_quality_checks(db: Session) -> QualityListResponse:
    latest_run_id = db.scalar(
        select(DataQualityResult.run_id)
        .order_by(DataQualityResult.updated_at.desc(), DataQualityResult.run_id.desc())
        .limit(1)
    )
    if latest_run_id is None:
        return QualityListResponse(items=[])

    rows = db.scalars(
        select(DataQualityResult)
        .where(DataQualityResult.run_id == latest_run_id)
        .order_by(DataQualityResult.rule_name.asc())
    ).all()

    items = [
        QualityCheckResponse(
            name=row.rule_name,
            checked=str(row.total_count),
            passed=str(row.passed_count),
            failed=str(row.failed_count),
            last_run=row.updated_at.isoformat(),
            status="pass" if row.status == "passed" else "fail",
            raw_status=row.status,
            pass_rate=float(row.pass_rate),
            run_id=row.run_id,
        )
        for row in rows
    ]
    return QualityListResponse(items=items)
