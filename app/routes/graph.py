import networkx as nx
from fastapi import APIRouter, Depends, Query

from app.core.graph_state import get_graph_dep, get_runtime_dep
from app.models.graph import (
    DateRange,
    GraphNodeDetailResponse,
    GraphResponse,
    GraphSearchResponse,
    GraphStatsResponse,
    RuntimeInfoResponse,
)
from app.services.data_runtime import DataRuntime
from app.services.graph_service import (
    get_graph_overview,
    get_node_detail,
    get_node_neighbourhood,
    get_runtime_info,
    search_nodes,
    trace_billing_subgraph,
)

router = APIRouter()

# Which date field to read for each node type.
# Only node types listed here get a date_ranges entry in the response.
_DATE_FIELDS: dict[str, str] = {
    "sales_order":   "creation_date",
    "billing_doc":   "billing_date",
    "journal_entry": "posting_date",
    "payment":       "clearing_date",
}

_SENTINEL = ("", "nan", "none")


@router.get("/stats", response_model=GraphStatsResponse)
def graph_stats(G: nx.DiGraph = Depends(get_graph_dep)) -> GraphStatsResponse:
    """
    Node and edge counts for the loaded O2C graph, broken down by type,
    plus min/max date ranges for key node types as a data-freshness check.
    """
    node_counts: dict[str, int] = {}
    edge_counts: dict[str, int] = {}
    # Accumulate raw ISO strings per node type in a single pass
    date_buckets: dict[str, list[str]] = {t: [] for t in _DATE_FIELDS}

    for _, data in G.nodes(data=True):
        node_type = data.get("node_type", "unknown")
        node_counts[node_type] = node_counts.get(node_type, 0) + 1

        field = _DATE_FIELDS.get(node_type)
        if field:
            raw = str(data.get(field) or "").strip()
            if raw.lower() not in _SENTINEL:
                date_buckets[node_type].append(raw)

    for _, _, data in G.edges(data=True):
        edge_type = data.get("edge_type", "unknown")
        edge_counts[edge_type] = edge_counts.get(edge_type, 0) + 1

    date_ranges = {
        node_type: DateRange(
            min=min(dates) if dates else None,
            max=max(dates) if dates else None,
            count=len(dates),
        )
        for node_type, dates in date_buckets.items()
    }

    return GraphStatsResponse(
        total_nodes=G.number_of_nodes(),
        total_edges=G.number_of_edges(),
        nodes_by_type=node_counts,
        edges_by_type=edge_counts,
        date_ranges=date_ranges,
    )


@router.get("/", response_model=GraphResponse)
def full_graph(
    G: nx.DiGraph = Depends(get_graph_dep),
    node_type: str | None = Query(default=None, description="Optional node type filter"),
    limit: int = Query(default=200, ge=1, le=1000, description="Maximum nodes to include"),
):
    """Return a limited overview slice of the live SAP graph."""
    return get_graph_overview(G, node_type=node_type, limit=limit)


@router.get("/runtime", response_model=RuntimeInfoResponse)
def runtime_info(runtime: DataRuntime = Depends(get_runtime_dep)) -> RuntimeInfoResponse:
    """Expose loaded table/view metadata for debugging and UI bootstrapping."""
    return get_runtime_info(runtime)


@router.get("/search", response_model=GraphSearchResponse)
def search(
    q: str = Query(..., min_length=1, description="Free-text search query"),
    node_type: str | None = Query(default=None, description="Optional node type filter"),
    limit: int = Query(default=25, ge=1, le=100, description="Maximum results"),
    G: nx.DiGraph = Depends(get_graph_dep),
) -> GraphSearchResponse:
    """Search nodes by ID, label, or metadata."""
    return search_nodes(G, q, node_type=node_type, limit=limit)


@router.get("/node/{node_id}", response_model=GraphNodeDetailResponse)
def node_detail(node_id: str, G: nx.DiGraph = Depends(get_graph_dep)) -> GraphNodeDetailResponse:
    """Return one node with its incoming and outgoing edges."""
    return get_node_detail(G, node_id)


@router.get("/neighbours/{node_id}", response_model=GraphResponse)
def neighbours(
    node_id: str,
    depth: int = Query(default=1, ge=1, le=4, description="Traversal depth"),
    limit: int = Query(default=200, ge=1, le=1000, description="Maximum nodes"),
    G: nx.DiGraph = Depends(get_graph_dep),
) -> GraphResponse:
    """Return a live neighbourhood subgraph around one node."""
    return get_node_neighbourhood(G, node_id, depth=depth, limit=limit)


@router.get("/trace/billing/{billing_doc_id}", response_model=GraphResponse)
def billing_trace(
    billing_doc_id: str,
    G: nx.DiGraph = Depends(get_graph_dep),
) -> GraphResponse:
    """Trace the core billing flow: sales order -> delivery -> billing -> journal -> payment."""
    return trace_billing_subgraph(G, billing_doc_id)
