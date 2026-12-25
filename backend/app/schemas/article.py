from datetime import date

from pydantic import BaseModel


class AbstractSectionResponse(BaseModel):
    label: str
    text: str


class ArticleResponse(BaseModel):
    id: str
    pmid: str
    title: str
    journal: str | None
    publication_date: date | None
    publication_year: int | None
    publication_type: list[str]
    authors: list[str]
    abstract: str | None
    abstract_sections: list[AbstractSectionResponse]
    mesh_terms: list[str]
    doi: str | None
    topic_ids: list[int]
    has_abstract: bool
    in_chat_corpus: bool
    in_embedding_sample: bool
    date_precision: str
    quality_status: str


class ArticleListResponse(BaseModel):
    items: list[ArticleResponse]
    page: int
    page_size: int
    total: int
    has_next: bool
    has_previous: bool
