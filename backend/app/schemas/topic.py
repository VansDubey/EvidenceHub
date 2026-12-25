from pydantic import BaseModel, ConfigDict


class TopicResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    gene_name: str
    disease_name: str
    description: str | None
    article_count: int = 0


class TopicDetailResponse(TopicResponse):
    pass


class TopicListResponse(BaseModel):
    items: list[TopicResponse]
    page: int
    page_size: int
    total: int


class TrendPointResponse(BaseModel):
    year: int | None
    count: int
    topic_id: int


class UnknownYearByTopicResponse(BaseModel):
    topic_id: int
    count: int


class TopicTrendsResponse(BaseModel):
    items: list[TrendPointResponse]
    unknown_year_count: int
    unknown_year_by_topic: list[UnknownYearByTopicResponse]
    is_synthetic: bool = False


class MeshFrequencyItemResponse(BaseModel):
    topic_id: int
    term: str
    count: int


class MeshFrequencyListResponse(BaseModel):
    items: list[MeshFrequencyItemResponse]
    is_synthetic: bool = False
