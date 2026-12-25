from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..core.security import get_current_user
from ..database import get_db
from ..models import User
from ..schemas.quality import QualityListResponse
from ..services.quality import list_quality_checks


router = APIRouter(prefix="/api/v1", tags=["quality"])


@router.get("/quality", response_model=QualityListResponse)
def read_quality(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> QualityListResponse:
    """Return persisted pipeline data quality checks."""
    return list_quality_checks(db)


@router.get("/quality-checks", response_model=QualityListResponse)
def read_quality_checks(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> QualityListResponse:
    """Alias returning persisted pipeline data quality checks."""
    return list_quality_checks(db)
