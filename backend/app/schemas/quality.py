from pydantic import BaseModel


class QualityCheckResponse(BaseModel):
    name: str
    checked: str
    passed: str
    failed: str
    last_run: str
    status: str
    raw_status: str
    pass_rate: float
    run_id: str


class QualityListResponse(BaseModel):
    items: list[QualityCheckResponse]
