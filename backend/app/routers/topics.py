from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import ArticleTopic, Topic
from ..schemas.topic import TopicDetailResponse, TopicListResponse


router = APIRouter(prefix="/api/v1/topics", tags=["topics"])


@router.get("", response_model=TopicListResponse)
def list_topics(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> TopicListResponse:
    """Return a stable, paginated list of research topics."""
    total = db.scalar(select(func.count()).select_from(Topic)) or 0
    topics = db.scalars(
        select(Topic)
        .order_by(Topic.gene_name, Topic.disease_name, Topic.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return TopicListResponse(
        items=topics,
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/{topic_id}", response_model=TopicDetailResponse)
def get_topic(
    topic_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> TopicDetailResponse:
    """Return one topic and the number of linked articles."""
    topic = db.get(Topic, topic_id)
    if topic is None:
        raise HTTPException(status_code=404, detail="Topic not found")

    article_count = db.scalar(
        select(func.count())
        .select_from(ArticleTopic)
        .where(ArticleTopic.topic_id == topic_id)
    ) or 0

    return TopicDetailResponse(
        id=topic.id,
        gene_name=topic.gene_name,
        disease_name=topic.disease_name,
        description=topic.description,
        article_count=article_count,
    )
