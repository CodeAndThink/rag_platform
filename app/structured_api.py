"""Questions about approved structured data."""
from fastapi import APIRouter, Depends, Request

from app.auth import Principal, current_user
from app.errors import ApiError
from app.pipeline import Pipeline
from app.schemas import DatasetView, StructuredRequest, StructuredResponse
from app.structured_query import StructuredQuery, readable

router = APIRouter(tags=["structured"])


@router.get("/v1/datasets", response_model=list[DatasetView])
def list_datasets(user: Principal = Depends(current_user)):
    return [DatasetView(name=name, description=item["description"], as_of=item["as_of"])
            for name, item in readable(user.role).items()]


@router.post("/v1/structured-query", response_model=StructuredResponse)
async def structured_query(body: StructuredRequest, request: Request, user: Principal = Depends(current_user)):
    if Pipeline.token_count(body.question) > 512:
        raise ApiError("QUESTION_TOO_LONG")
    service: StructuredQuery = request.app.state.structured
    return await service.query(body.question, body.dataset, user.role, request.state.trace_id)
