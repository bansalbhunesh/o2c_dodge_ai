from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from app.models.graph import GraphResponse


class ChatQueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class ChatEvidenceItem(BaseModel):
    title: str
    rows: list[dict[str, Any]]


class ChatQueryResponse(BaseModel):
    answer: str
    query_type: Literal["sql", "graph", "guardrail", "fallback"]
    sql: Optional[str] = None
    graph: Optional[GraphResponse] = None
    highlight_node_ids: list[str] = []
    evidence: list[ChatEvidenceItem] = []
    request_id: Optional[str] = None
