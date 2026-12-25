from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, selectinload

from ..models import AgentRun, Article, AuditLog, Dossier, DossierCitation, Topic, User
from ..schemas.dossier import (
    AgentStepResponse,
    AuditEntryResponse,
    AuditListResponse,
    DossierDraftRequest,
    DossierListResponse,
    DossierResponse,
    DossierUpdateRequest,
    EvidenceGroupSchema,
)
from .topics import resolve_topic


FINALIZED_STATUSES = {"approved", "rejected"}


def _group_citations(
    citations: list[DossierCitation],
    evidence_type: str,
) -> list[EvidenceGroupSchema]:
    grouped: OrderedDict[str, list[str]] = OrderedDict()
    for citation in sorted(citations, key=lambda c: c.id):
        if citation.evidence_type != evidence_type:
            continue
        note = citation.evidence_text or ""
        pmid = citation.article.pmid if citation.article is not None else str(citation.article_id)
        grouped.setdefault(note, []).append(pmid)
    return [
        EvidenceGroupSchema(note=note, pmids=pmids)
        for note, pmids in grouped.items()
    ]


def _serialize_audit_entry(entry: AuditLog) -> AuditEntryResponse:
    comment: str | None = None
    if isinstance(entry.new_value, dict):
        raw_comment = entry.new_value.get("comment")
        if isinstance(raw_comment, str) and raw_comment.strip():
            comment = raw_comment.strip()
    user_label = (
        entry.user.name
        if entry.user is not None
        else (str(entry.user_id) if entry.user_id is not None else "system")
    )
    return AuditEntryResponse(
        id=str(entry.id),
        dossier_id=str(entry.entity_id),
        user=user_label,
        action=entry.action,
        comment=comment,
        created_at=entry.created_at.isoformat(),
    )


def _load_agent_trace(db: Session, topic: Topic | None) -> list[AgentStepResponse]:
    """Load the latest AgentRun tool trace matching the dossier's topic (no direct FK yet)."""
    if topic is None:
        return []
    agent_run = db.scalar(
        select(AgentRun)
        .where(func.lower(AgentRun.topic) == topic.gene_name.lower())
        .order_by(AgentRun.created_at.desc(), AgentRun.id.desc())
        .limit(1)
    )
    if agent_run is None or not isinstance(agent_run.tool_calls_json, list):
        return []
    steps: list[AgentStepResponse] = []
    for idx, raw_step in enumerate(agent_run.tool_calls_json, start=1):
        if not isinstance(raw_step, dict):
            continue
        step_status = "failed" if raw_step.get("status") == "failed" else "complete"
        steps.append(
            AgentStepResponse(
                number=int(raw_step.get("number", idx)),
                tool=str(raw_step.get("tool", "unknown")),
                input=str(raw_step.get("input", "")),
                output=str(raw_step.get("output", "")),
                status=step_status,
            )
        )
    return steps


def _load_audit_entries(db: Session, dossier_id: int) -> list[AuditEntryResponse]:
    entries = db.scalars(
        select(AuditLog)
        .options(selectinload(AuditLog.user))
        .where(AuditLog.entity_type == "dossier", AuditLog.entity_id == dossier_id)
        .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
    ).all()
    return [_serialize_audit_entry(entry) for entry in entries]


def _serialize_dossier(
    db: Session,
    dossier: Dossier,
    *,
    include_details: bool = False,
) -> DossierResponse:
    created_by_label = (
        dossier.creator.name if dossier.creator is not None else str(dossier.created_by)
    )
    reviewed_by_label = (
        dossier.reviewer.name
        if dossier.reviewer is not None
        else (str(dossier.reviewed_by) if dossier.reviewed_by is not None else None)
    )
    return DossierResponse(
        id=str(dossier.id),
        topic_id=dossier.topic_id,
        title=dossier.title,
        summary=dossier.summary or "",
        status=dossier.status,
        supporting=_group_citations(dossier.citations, "supporting"),
        contradicting=_group_citations(dossier.citations, "contradicting"),
        created_by=created_by_label,
        reviewed_by=reviewed_by_label,
        reviewed_at=dossier.reviewed_at.isoformat() if dossier.reviewed_at else None,
        updated_at=dossier.updated_at.isoformat(),
        agent_trace=_load_agent_trace(db, dossier.topic) if include_details else [],
        audit_log=_load_audit_entries(db, dossier.id) if include_details else [],
    )


def _resolve_citation_rows(
    db: Session,
    supporting: list[EvidenceGroupSchema],
    contradicting: list[EvidenceGroupSchema],
) -> list[tuple[int, str, str]]:
    """Validate all referenced PMIDs against articles and deduplicate (article_id, evidence_type)."""
    requested_pmids: set[str] = set()
    for group in (*supporting, *contradicting):
        for pmid in group.pmids:
            cleaned = pmid.strip()
            if cleaned:
                requested_pmids.add(cleaned)

    pmid_to_id: dict[str, int] = {}
    if requested_pmids:
        rows = db.execute(
            select(Article.pmid, Article.id).where(Article.pmid.in_(requested_pmids))
        ).all()
        pmid_to_id = {pmid: int(article_id) for pmid, article_id in rows}
        missing = sorted(requested_pmids - set(pmid_to_id))
        if missing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Referenced PMID(s) not found: {', '.join(missing)}",
            )

    deduped: OrderedDict[tuple[int, str], str] = OrderedDict()
    for evidence_type, groups in (
        ("supporting", supporting),
        ("contradicting", contradicting),
    ):
        for group in groups:
            note = group.note.strip()
            for raw_pmid in group.pmids:
                cleaned = raw_pmid.strip()
                if not cleaned:
                    continue
                key = (pmid_to_id[cleaned], evidence_type)
                if key not in deduped:
                    deduped[key] = note
    return [(article_id, ev_type, note) for (article_id, ev_type), note in deduped.items()]


def _get_dossier_or_404(db: Session, dossier_id: int) -> Dossier:
    dossier = db.scalar(
        select(Dossier)
        .options(
            selectinload(Dossier.topic),
            selectinload(Dossier.creator),
            selectinload(Dossier.reviewer),
            selectinload(Dossier.citations).selectinload(DossierCitation.article),
        )
        .where(Dossier.id == dossier_id)
    )
    if dossier is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dossier not found",
        )
    return dossier


def create_dossier_draft(
    db: Session,
    payload: DossierDraftRequest,
    current_user: User,
) -> DossierResponse:
    title = payload.title.strip()
    if not title:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Dossier title must not be blank",
        )
    topic = db.get(Topic, payload.topic_id)
    if topic is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Topic not found",
        )
    citation_rows = _resolve_citation_rows(db, payload.supporting, payload.contradicting)

    try:
        dossier = Dossier(
            topic_id=topic.id,
            created_by=current_user.id,
            title=title,
            summary=payload.summary.strip() if payload.summary else None,
            status=payload.status,
        )
        db.add(dossier)
        db.flush()

        for article_id, ev_type, note in citation_rows:
            db.add(
                DossierCitation(
                    dossier_id=dossier.id,
                    article_id=article_id,
                    evidence_type=ev_type,
                    evidence_text=note or None,
                )
            )

        db.add(
            AuditLog(
                user_id=current_user.id,
                entity_type="dossier",
                entity_id=dossier.id,
                action="created",
                old_value=None,
                new_value={
                    "status": dossier.status,
                    "title": dossier.title,
                    "citation_count": len(citation_rows),
                },
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    loaded = _get_dossier_or_404(db, dossier.id)
    return _serialize_dossier(db, loaded, include_details=True)


def list_dossiers_paginated(
    db: Session,
    *,
    page: int,
    page_size: int,
    status_filter: str | None = None,
    topic: str | None = None,
) -> DossierListResponse:
    filters = []
    if status_filter is not None:
        filters.append(Dossier.status == status_filter)
    if topic is not None:
        resolved = resolve_topic(db, topic)
        filters.append(Dossier.topic_id == resolved.id)

    total = int(
        db.scalar(select(func.count()).select_from(Dossier).where(*filters)) or 0
    )
    dossiers = db.scalars(
        select(Dossier)
        .options(
            selectinload(Dossier.topic),
            selectinload(Dossier.creator),
            selectinload(Dossier.reviewer),
            selectinload(Dossier.citations).selectinload(DossierCitation.article),
        )
        .where(*filters)
        .order_by(Dossier.updated_at.desc(), Dossier.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return DossierListResponse(
        items=[_serialize_dossier(db, d, include_details=False) for d in dossiers],
        page=page,
        page_size=page_size,
        total=total,
        has_next=(page * page_size) < total,
        has_previous=page > 1,
    )


def get_dossier_detail(db: Session, dossier_id: int) -> DossierResponse:
    dossier = _get_dossier_or_404(db, dossier_id)
    return _serialize_dossier(db, dossier, include_details=True)


def update_dossier_draft(
    db: Session,
    dossier_id: int,
    payload: DossierUpdateRequest,
    current_user: User,
) -> DossierResponse:
    dossier = _get_dossier_or_404(db, dossier_id)
    if dossier.status in FINALIZED_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot modify a dossier that is already {dossier.status}",
        )
    if current_user.role != "approver" and dossier.created_by != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the dossier creator or an approver may edit this dossier",
        )

    old_snapshot: dict[str, Any] = {
        "title": dossier.title,
        "summary": dossier.summary,
        "status": dossier.status,
    }

    replace_citations = payload.supporting is not None or payload.contradicting is not None
    new_citation_rows: list[tuple[int, str, str]] = []
    if replace_citations:
        supporting = (
            payload.supporting
            if payload.supporting is not None
            else _group_citations(dossier.citations, "supporting")
        )
        contradicting = (
            payload.contradicting
            if payload.contradicting is not None
            else _group_citations(dossier.citations, "contradicting")
        )
        new_citation_rows = _resolve_citation_rows(db, supporting, contradicting)

    try:
        if payload.title is not None:
            cleaned_title = payload.title.strip()
            if not cleaned_title:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Dossier title must not be blank",
                )
            dossier.title = cleaned_title
        if payload.summary is not None:
            dossier.summary = payload.summary.strip() or None
        if payload.status is not None:
            dossier.status = payload.status
        dossier.updated_at = datetime.now(timezone.utc)

        if replace_citations:
            db.execute(
                delete(DossierCitation).where(DossierCitation.dossier_id == dossier.id)
            )
            for article_id, ev_type, note in new_citation_rows:
                db.add(
                    DossierCitation(
                        dossier_id=dossier.id,
                        article_id=article_id,
                        evidence_type=ev_type,
                        evidence_text=note or None,
                    )
                )

        new_snapshot: dict[str, Any] = {
            "title": dossier.title,
            "summary": dossier.summary,
            "status": dossier.status,
        }
        if payload.comment and payload.comment.strip():
            new_snapshot["comment"] = payload.comment.strip()

        db.add(
            AuditLog(
                user_id=current_user.id,
                entity_type="dossier",
                entity_id=dossier.id,
                action="updated",
                old_value=old_snapshot,
                new_value=new_snapshot,
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    loaded = _get_dossier_or_404(db, dossier.id)
    return _serialize_dossier(db, loaded, include_details=True)


def review_dossier(
    db: Session,
    dossier_id: int,
    *,
    target_status: str,
    comment: str | None,
    approver: User,
) -> DossierResponse:
    dossier = _get_dossier_or_404(db, dossier_id)
    if dossier.status in FINALIZED_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Dossier is already {dossier.status}",
        )

    old_status = dossier.status
    now = datetime.now(timezone.utc)
    try:
        dossier.status = target_status
        dossier.reviewed_by = approver.id
        dossier.reviewed_at = now
        dossier.updated_at = now

        new_val: dict[str, Any] = {
            "status": target_status,
            "reviewed_by": approver.id,
            "reviewed_at": now.isoformat(),
        }
        if comment and comment.strip():
            new_val["comment"] = comment.strip()

        db.add(
            AuditLog(
                user_id=approver.id,
                entity_type="dossier",
                entity_id=dossier.id,
                action=target_status,
                old_value={"status": old_status},
                new_value=new_val,
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    loaded = _get_dossier_or_404(db, dossier.id)
    return _serialize_dossier(db, loaded, include_details=True)


def list_dossier_audit(db: Session, dossier_id: int) -> AuditListResponse:
    _get_dossier_or_404(db, dossier_id)
    return AuditListResponse(items=_load_audit_entries(db, dossier_id))
