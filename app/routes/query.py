from fastapi import APIRouter, Depends

from app.core.graph_state import get_runtime_dep
from app.middleware.request_id import get_request_id
from app.models.query import ChatQueryRequest, ChatQueryResponse
from app.services.data_runtime import DataRuntime
from app.services.query_service import answer_question


router = APIRouter()


@router.post("/chat", response_model=ChatQueryResponse)
async def chat_query(
    payload: ChatQueryRequest,
    runtime: DataRuntime = Depends(get_runtime_dep),
) -> ChatQueryResponse:
    response = await answer_question(payload.question, runtime)
    response.request_id = get_request_id()
    return response
