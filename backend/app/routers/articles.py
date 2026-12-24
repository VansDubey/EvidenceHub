from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Article, ArticleTopic, Topic
from ..schemas.article import ArticleListResponse


router = APIRouter(prefix="/api/v1/articles", tags=["articles"])


@router.get("", response_model=ArticleListResponse)
def list_articles(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    topic_id: int | None = Query(default=None, ge=1),
    q: str | None = Query(default=None, min_length=1),
    db: Session = Depends(get_db),
) -> ArticleListResponse:
    """Return paginated article summaries with optional topic and title filters."""
    filters = []
    if topic_id is not None:
        if db.get(Topic, topic_id) is None:
            raise HTTPException(status_code=404, detail="Topic not found")
        filters.append(
            Article.article_topics.any(ArticleTopic.topic_id == topic_id)
        )

    if q is not None:
        filters.append(Article.title.ilike(f"%{q}%"))

    total = db.scalar(
        select(func.count()).select_from(Article).where(*filters)
    ) or 0
    articles = db.scalars(
        select(Article)
        .where(*filters)
        .order_by(
            Article.publication_date.desc().nulls_last(),
            Article.id.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return ArticleListResponse(
        items=articles,
        page=page,
        page_size=page_size,
        total=total,
    )
