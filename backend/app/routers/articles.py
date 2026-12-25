from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..core.security import get_current_user
from ..database import get_db
from ..models import User
from ..schemas.article import ArticleListResponse, ArticleResponse
from ..services.articles import (
    SortByField,
    SortOrder,
    get_article_by_pmid,
    list_articles_filtered,
)


router = APIRouter(prefix="/api/v1/articles", tags=["articles"])


@router.get("", response_model=ArticleListResponse)
def list_articles(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    topic: str | None = Query(default=None, min_length=1),
    topic_id: int | None = Query(default=None, ge=1),
    year: int | None = Query(default=None),
    year_from: int | None = Query(default=None),
    year_to: int | None = Query(default=None),
    publication_type: str | None = Query(default=None, min_length=1),
    q: str | None = Query(default=None, min_length=1),
    has_abstract: bool | None = Query(default=None),
    in_embedding_sample: bool | None = Query(default=None),
    in_chat_corpus: bool | None = Query(default=None),
    sort_by: SortByField = Query(default="publication_date"),
    sort_order: SortOrder = Query(default="desc"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> ArticleListResponse:
    """Return paginated articles with multi-field filters."""
    return list_articles_filtered(
        db,
        page=page,
        page_size=page_size,
        topic=topic,
        topic_id=topic_id,
        year=year,
        year_from=year_from,
        year_to=year_to,
        publication_type=publication_type,
        q=q,
        has_abstract=has_abstract,
        in_embedding_sample=in_embedding_sample,
        in_chat_corpus=in_chat_corpus,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.get("/{pmid}", response_model=ArticleResponse)
def read_article(
    pmid: str,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> ArticleResponse:
    """Return full article metadata by PMID."""
    return get_article_by_pmid(db, pmid)
