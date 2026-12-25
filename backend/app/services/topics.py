from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import ArticleTopic, MeshTermFrequency, Topic, TopicYearTrend
from ..schemas.topic import (
    MeshFrequencyItemResponse,
    MeshFrequencyListResponse,
    TopicDetailResponse,
    TopicListResponse,
    TopicResponse,
    TopicTrendsResponse,
    TrendPointResponse,
    UnknownYearByTopicResponse,
)


def resolve_topic(db: Session, topic_ref: str | int) -> Topic:
    """Resolve a topic by numeric ID or case-insensitive gene slug, or raise 404."""
    ref_str = str(topic_ref).strip()
    topic: Topic | None = None
    if ref_str.isdigit():
        topic = db.get(Topic, int(ref_str))
    if topic is None and ref_str:
        topic = db.scalar(
            select(Topic).where(func.lower(Topic.gene_name) == ref_str.lower())
        )
    if topic is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Topic not found",
        )
    return topic


def list_topics_paginated(
    db: Session,
    *,
    page: int,
    page_size: int,
) -> TopicListResponse:
    total = db.scalar(select(func.count()).select_from(Topic)) or 0
    rows = db.execute(
        select(Topic, func.count(ArticleTopic.article_id).label("article_count"))
        .outerjoin(ArticleTopic, ArticleTopic.topic_id == Topic.id)
        .group_by(Topic.id)
        .order_by(Topic.gene_name, Topic.disease_name, Topic.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    items = [
        TopicResponse(
            id=topic.id,
            gene_name=topic.gene_name,
            disease_name=topic.disease_name,
            description=topic.description,
            article_count=int(article_count or 0),
        )
        for topic, article_count in rows
    ]
    return TopicListResponse(
        items=items,
        page=page,
        page_size=page_size,
        total=int(total),
    )


def get_topic_detail(db: Session, topic_ref: str) -> TopicDetailResponse:
    topic = resolve_topic(db, topic_ref)
    article_count = (
        db.scalar(
            select(func.count())
            .select_from(ArticleTopic)
            .where(ArticleTopic.topic_id == topic.id)
        )
        or 0
    )
    return TopicDetailResponse(
        id=topic.id,
        gene_name=topic.gene_name,
        disease_name=topic.disease_name,
        description=topic.description,
        article_count=int(article_count),
    )


def get_topic_trends(
    db: Session,
    topic_ref: str,
    *,
    year_from: int | None = None,
    year_to: int | None = None,
) -> TopicTrendsResponse:
    topic = resolve_topic(db, topic_ref)
    slug = topic.gene_name.lower()

    rows = db.scalars(
        select(TopicYearTrend)
        .where(TopicYearTrend.topic_slug == slug)
        .order_by(TopicYearTrend.publication_year.asc().nulls_last())
    ).all()

    items: list[TrendPointResponse] = []
    unknown_year_count = 0
    for row in rows:
        if row.publication_year is None:
            unknown_year_count += int(row.article_count)
            continue
        if year_from is not None and row.publication_year < year_from:
            continue
        if year_to is not None and row.publication_year > year_to:
            continue
        items.append(
            TrendPointResponse(
                year=row.publication_year,
                count=int(row.article_count),
                topic_id=topic.id,
            )
        )

    unknown_by_topic = (
        [UnknownYearByTopicResponse(topic_id=topic.id, count=unknown_year_count)]
        if unknown_year_count > 0
        else []
    )
    return TopicTrendsResponse(
        items=items,
        unknown_year_count=unknown_year_count,
        unknown_year_by_topic=unknown_by_topic,
        is_synthetic=False,
    )


def get_topic_mesh(
    db: Session,
    topic_ref: str,
    *,
    limit: int = 50,
) -> MeshFrequencyListResponse:
    topic = resolve_topic(db, topic_ref)
    slug = topic.gene_name.lower()

    rows = db.scalars(
        select(MeshTermFrequency)
        .where(MeshTermFrequency.topic_slug == slug)
        .order_by(
            MeshTermFrequency.article_count.desc(),
            MeshTermFrequency.descriptor_name.asc(),
        )
        .limit(limit)
    ).all()

    return MeshFrequencyListResponse(
        items=[
            MeshFrequencyItemResponse(
                topic_id=topic.id,
                term=row.descriptor_name,
                count=int(row.article_count),
            )
            for row in rows
        ],
        is_synthetic=False,
    )
