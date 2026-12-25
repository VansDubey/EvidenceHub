from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy.orm import Session

from ..core.security import get_current_user, require_role
from ..database import get_db
from ..models import User
from ..schemas.dossier import (
    AuditListResponse,
    DossierDraftRequest,
    DossierListResponse,
    DossierRejectRequest,
    DossierResponse,
    DossierReviewRequest,
    DossierStatus,
    DossierUpdateRequest,
)
from ..services.dossiers import (
    create_dossier_draft,
    get_dossier_detail,
    list_dossier_audit,
    list_dossiers_paginated,
    review_dossier,
    update_dossier_draft,
)


router = APIRouter(prefix="/api/v1/dossiers", tags=["dossiers"])


@router.post(
    "/draft",
    response_model=DossierResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_draft(
    payload: DossierDraftRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DossierResponse:
    """Create a new draft or pending_approval dossier with validated citations and audit entry."""
    return create_dossier_draft(db, payload, current_user)


@router.get("", response_model=DossierListResponse)
def list_dossiers(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status_filter: DossierStatus | None = Query(default=None, alias="status"),
    topic: str | None = Query(default=None, min_length=1),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> DossierListResponse:
    """Return paginated dossiers with optional status and topic filters."""
    return list_dossiers_paginated(
        db,
        page=page,
        page_size=page_size,
        status_filter=status_filter,
        topic=topic,
    )


@router.get("/{dossier_id}", response_model=DossierResponse)
def read_dossier(
    dossier_id: int = Path(ge=1),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> DossierResponse:
    """Return full dossier detail including citations, agent trace, and audit history."""
    return get_dossier_detail(db, dossier_id)


@router.patch("/{dossier_id}", response_model=DossierResponse)
def patch_dossier(
    payload: DossierUpdateRequest,
    dossier_id: int = Path(ge=1),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DossierResponse:
    """Edit mutable fields of a non-finalized dossier (creator or approver only)."""
    return update_dossier_draft(db, dossier_id, payload, current_user)


@router.post("/{dossier_id}/approve", response_model=DossierResponse)
def approve_dossier(
    dossier_id: int = Path(ge=1),
    payload: DossierReviewRequest | None = None,
    db: Session = Depends(get_db),
    approver: User = Depends(require_role("approver")),
) -> DossierResponse:
    """Approve a non-finalized dossier (approver role ONLY) and write an audit log entry."""
    return review_dossier(
        db,
        dossier_id,
        target_status="approved",
        comment=payload.comment if payload else None,
        approver=approver,
    )


@router.post("/{dossier_id}/reject", response_model=DossierResponse)
def reject_dossier(
    payload: DossierRejectRequest,
    dossier_id: int = Path(ge=1),
    db: Session = Depends(get_db),
    approver: User = Depends(require_role("approver")),
) -> DossierResponse:
    """Reject a non-finalized dossier (approver role ONLY) and write an audit log entry."""
    return review_dossier(
        db,
        dossier_id,
        target_status="rejected",
        comment=payload.comment,
        approver=approver,
    )


@router.get("/{dossier_id}/audit", response_model=AuditListResponse)
def read_dossier_audit(
    dossier_id: int = Path(ge=1),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> AuditListResponse:
    """Return chronological audit entries for a dossier."""
    return list_dossier_audit(db, dossier_id)
