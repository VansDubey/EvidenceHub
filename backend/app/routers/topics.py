from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..core.security import get_current_user
from ..database import get_db
from ..models import User
from ..schemas.topic import (
    MeshFrequencyListResponse,
    TopicDetailResponse,
    TopicListResponse,
    TopicTrendsResponse,
)
from ..services.topics import (
    get_topic_detail,
    get_topic_mesh,
    get_topic_trends,
    list_topics_paginated,
)


router = APIRouter(prefix="/api/v1/topics", tags=["topics"])


@router.get("", response_model=TopicListResponse)
def list_topics(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> TopicListResponse:
    """Return a stable, paginated list of research topics with article counts."""
    return list_topics_paginated(db, page=page, page_size=page_size)


@router.get("/{topic_id}", response_model=TopicDetailResponse)
def get_topic(
    topic_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> TopicDetailResponse:
    """Return one topic (by numeric ID or gene slug) and its linked article count."""
    return get_topic_detail(db, topic_id)


@router.get("/{topic_id}/trends", response_model=TopicTrendsResponse)
def read_topic_trends(
    topic_id: str,
    year_from: int | None = Query(default=None),
    year_to: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> TopicTrendsResponse:
    """Return publication year trends for a topic from Gold topic_year_trends."""
    return get_topic_trends(db, topic_id, year_from=year_from, year_to=year_to)


@router.get("/{topic_id}/mesh", response_model=MeshFrequencyListResponse)
def read_topic_mesh(
    topic_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> MeshFrequencyListResponse:
    """Return top MeSH descriptor frequencies for a topic from Gold mesh_term_frequency."""
    return get_topic_mesh(db, topic_id, limit=limit)
