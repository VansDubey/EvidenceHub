from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


DossierStatus = Literal["draft", "pending_approval", "approved", "rejected"]
DraftInitialStatus = Literal["draft", "pending_approval"]


class EvidenceGroupSchema(BaseModel):
    note: str = ""
    pmids: list[str] = Field(default_factory=list)


class AgentStepResponse(BaseModel):
    number: int
    tool: str
    input: str
    output: str
    status: Literal["complete", "failed"] = "complete"


class AuditEntryResponse(BaseModel):
    id: str
    dossier_id: str
    user: str
    action: str
    comment: str | None = None
    created_at: str


class AuditListResponse(BaseModel):
    items: list[AuditEntryResponse]


class DossierDraftRequest(BaseModel):
    title: str = Field(min_length=1)
    summary: str = ""
    topic_id: int = Field(ge=1)
    status: DraftInitialStatus = "draft"
    supporting: list[EvidenceGroupSchema] = Field(default_factory=list)
    contradicting: list[EvidenceGroupSchema] = Field(default_factory=list)


class DossierUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1)
    summary: str | None = None
    status: DraftInitialStatus | None = None
    supporting: list[EvidenceGroupSchema] | None = None
    contradicting: list[EvidenceGroupSchema] | None = None
    comment: str | None = None


class DossierReviewRequest(BaseModel):
    comment: str | None = None


class DossierRejectRequest(BaseModel):
    comment: str = Field(min_length=1)


class DossierResponse(BaseModel):
    id: str
    topic_id: int
    title: str
    summary: str
    status: DossierStatus
    supporting: list[EvidenceGroupSchema]
    contradicting: list[EvidenceGroupSchema]
    created_by: str
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    updated_at: str
    agent_trace: list[AgentStepResponse] = Field(default_factory=list)
    audit_log: list[AuditEntryResponse] = Field(default_factory=list)


class DossierListResponse(BaseModel):
    items: list[DossierResponse]
    page: int
    page_size: int
    total: int
    has_next: bool
    has_previous: bool
