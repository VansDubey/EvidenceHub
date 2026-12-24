from pydantic import BaseModel, ConfigDict


class TopicResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    gene_name: str
    disease_name: str
    description: str | None


class TopicDetailResponse(TopicResponse):
    article_count: int


class TopicListResponse(BaseModel):
    items: list[TopicResponse]
    page: int
    page_size: int
    total: int
