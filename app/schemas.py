from pydantic import BaseModel, Field


class SearchFilters(BaseModel):
    document_ids: list[str] | None = Field(default=None, max_length=200)
    metadata: dict[str, str | int | bool] = Field(default_factory=dict)


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=10000)
    filters: SearchFilters | None = None


class Citation(BaseModel):
    document_id: str
    document_name: str
    page: int | None
    chunk_id: str
    excerpt: str


class QueryResponse(BaseModel):
    status: str
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    trace_id: str


class DatasetView(BaseModel):
    name: str
    description: str
    as_of: str


class StructuredRequest(BaseModel):
    question: str = Field(min_length=1, max_length=10000)
    dataset: str = Field(min_length=1, max_length=100)


class DataSource(BaseModel):
    dataset: str
    description: str
    as_of: str
    queried_at: str
    conditions: list[str]
    result_excerpt: str
    row_count: int
    truncated: bool


class StructuredResponse(BaseModel):
    status: str
    answer: str
    sources: list[DataSource] = Field(default_factory=list)
    trace_id: str
