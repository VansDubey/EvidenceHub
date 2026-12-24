from datetime import date

from pydantic import BaseModel, ConfigDict


class ArticleSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    pmid: str
    title: str
    journal: str | None
    publication_date: date | None
    doi: str | None


class ArticleListResponse(BaseModel):
    items: list[ArticleSummaryResponse]
    page: int
    page_size: int
    total: int
