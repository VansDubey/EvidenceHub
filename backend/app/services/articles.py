from __future__ import annotations

from typing import Literal

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..models import Article, ArticleTopic
from ..schemas.article import ArticleListResponse, ArticleResponse
from .topics import resolve_topic


SortByField = Literal["publication_date", "publication_year", "title", "pmid", "id"]
SortOrder = Literal["asc", "desc"]

_CONTRACT_PRECISIONS = {"day", "month", "year"}


def _serialize_article(article: Article) -> ArticleResponse:
    pub_types = (
        [str(item) for item in article.publication_types]
        if isinstance(article.publication_types, list)
        else []
    )
    topic_ids = sorted(link.topic_id for link in article.article_topics)
    has_abstract = bool(article.abstract and article.abstract.strip())
    precision = (
        article.date_precision
        if article.date_precision in _CONTRACT_PRECISIONS
        else "unknown"
    )
    return ArticleResponse(
        id=str(article.id),
        pmid=article.pmid,
        title=article.title,
        journal=article.journal,
        publication_date=article.publication_date,
        publication_year=article.publication_year,
        publication_type=pub_types,
        authors=[],
        abstract=article.abstract,
        abstract_sections=[],
        mesh_terms=[],
        doi=article.doi,
        topic_ids=topic_ids,
        has_abstract=has_abstract,
        in_chat_corpus=bool(article.in_embedding_sample),
        in_embedding_sample=bool(article.in_embedding_sample),
        date_precision=precision,
        quality_status=article.quality_status,
    )


def list_articles_filtered(
    db: Session,
    *,
    page: int,
    page_size: int,
    topic: str | None = None,
    topic_id: int | None = None,
    year: int | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    publication_type: str | None = None,
    q: str | None = None,
    has_abstract: bool | None = None,
    in_embedding_sample: bool | None = None,
    in_chat_corpus: bool | None = None,
    sort_by: SortByField = "publication_date",
    sort_order: SortOrder = "desc",
) -> ArticleListResponse:
    filters = []

    topic_ref = topic if topic is not None else (str(topic_id) if topic_id is not None else None)
    if topic_ref is not None:
        resolved = resolve_topic(db, topic_ref)
        filters.append(
            Article.article_topics.any(ArticleTopic.topic_id == resolved.id)
        )

    if year is not None:
        filters.append(Article.publication_year == year)
    if year_from is not None:
        filters.append(Article.publication_year >= year_from)
    if year_to is not None:
        filters.append(Article.publication_year <= year_to)

    if publication_type is not None and publication_type.strip():
        filters.append(Article.publication_types.contains([publication_type.strip()]))

    if q is not None and q.strip():
        pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                Article.title.ilike(pattern),
                Article.abstract.ilike(pattern),
                Article.pmid.ilike(pattern),
            )
        )

    if has_abstract is True:
        filters.append(
            Article.abstract.is_not(None) & (func.length(func.trim(Article.abstract)) > 0)
        )
    elif has_abstract is False:
        filters.append(
            Article.abstract.is_(None) | (func.length(func.trim(Article.abstract)) == 0)
        )

    sample_filter = (
        in_embedding_sample if in_embedding_sample is not None else in_chat_corpus
    )
    if sample_filter is not None:
        filters.append(Article.in_embedding_sample.is_(sample_filter))

    total = int(
        db.scalar(select(func.count()).select_from(Article).where(*filters)) or 0
    )

    sort_columns = {
        "publication_date": Article.publication_date,
        "publication_year": Article.publication_year,
        "title": Article.title,
        "pmid": Article.pmid,
        "id": Article.id,
    }
    primary_col = sort_columns[sort_by]
    if sort_order == "asc":
        order_clauses = (primary_col.asc().nulls_last(), Article.id.asc())
    else:
        order_clauses = (primary_col.desc().nulls_last(), Article.id.desc())

    articles = db.scalars(
        select(Article)
        .options(selectinload(Article.article_topics))
        .where(*filters)
        .order_by(*order_clauses)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    items = [_serialize_article(article) for article in articles]
    has_previous = page > 1
    has_next = (page * page_size) < total
    return ArticleListResponse(
        items=items,
        page=page,
        page_size=page_size,
        total=total,
        has_next=has_next,
        has_previous=has_previous,
    )


def get_article_by_pmid(db: Session, pmid: str) -> ArticleResponse:
    article = db.scalar(
        select(Article)
        .options(selectinload(Article.article_topics))
        .where(Article.pmid == pmid.strip())
    )
    if article is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Article not found",
        )
    return _serialize_article(article)
