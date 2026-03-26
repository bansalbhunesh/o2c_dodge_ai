from typing import Any, Optional

from pydantic import BaseModel


class Node(BaseModel):
    id: str
    label: str
    type: str
    properties: dict[str, Any] = {}


class Edge(BaseModel):
    id: str
    source: str
    target: str
    relationship: str
    weight: Optional[float] = None
    properties: dict[str, Any] = {}


class GraphResponse(BaseModel):
    nodes: list[Node]
    edges: list[Edge]
    meta: dict[str, Any] = {}


class DateRange(BaseModel):
    min: Optional[str] = None   # ISO 8601, None if no valid dates found
    max: Optional[str] = None
    count: int = 0              # number of nodes that had a parseable date


class GraphStatsResponse(BaseModel):
    total_nodes:    int
    total_edges:    int
    nodes_by_type:  dict[str, int]
    edges_by_type:  dict[str, int]
    date_ranges:    dict[str, DateRange]  # keyed by node_type


class GraphNodeDetailResponse(BaseModel):
    node: Node
    incoming: list[Edge]
    outgoing: list[Edge]
    meta: dict[str, Any] = {}


class GraphSearchResponse(BaseModel):
    query: str
    total: int
    items: list[Node]


class RuntimeInfoResponse(BaseModel):
    data_dir: str
    tables: list[str]
    views: list[str]
    graph_nodes: int
    graph_edges: int
