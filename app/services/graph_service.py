"""
Graph exploration helpers for the live SAP O2C graph.
"""

from __future__ import annotations

from collections import deque
from typing import Any, Iterable, Optional

import networkx as nx
from fastapi import HTTPException

from app.models.graph import (
    Edge,
    GraphNodeDetailResponse,
    GraphResponse,
    GraphSearchResponse,
    Node,
    RuntimeInfoResponse,
)
from app.services.data_runtime import DataRuntime


def _label_for_node(node_id: str, data: dict[str, Any]) -> str:
    node_type = data.get("node_type", "unknown")
    label_fields = {
        "customer": ("name", "customer"),
        "product": ("description", "product"),
        "sales_order": ("sales_order",),
        "delivery": ("delivery_document",),
        "billing_doc": ("billing_document",),
        "journal_entry": ("accounting_document",),
        "payment": ("accounting_document",),
    }
    for field in label_fields.get(node_type, ()):
        value = data.get(field)
        if value:
            return str(value)
    return str(node_id)


def _node_to_model(node_id: str, data: dict[str, Any]) -> Node:
    properties = {key: value for key, value in data.items() if key != "node_type"}
    return Node(
        id=str(node_id),
        label=_label_for_node(str(node_id), data),
        type=str(data.get("node_type", "unknown")),
        properties=properties,
    )


def _edge_to_model(source: str, target: str, data: dict[str, Any]) -> Edge:
    relationship = str(data.get("edge_type", "RELATED_TO"))
    properties = {key: value for key, value in data.items() if key != "edge_type"}
    return Edge(
        id=f"{source}:{relationship}:{target}",
        source=str(source),
        target=str(target),
        relationship=relationship,
        properties=properties,
    )


def _subgraph_response(
    G: nx.DiGraph,
    node_ids: Iterable[str],
    *,
    meta: Optional[dict[str, Any]] = None,
) -> GraphResponse:
    node_set = {str(node_id) for node_id in node_ids if node_id in G}
    subgraph = G.subgraph(node_set)
    return GraphResponse(
        nodes=[_node_to_model(node_id, G.nodes[node_id]) for node_id in node_set],
        edges=[_edge_to_model(src, dst, data) for src, dst, data in subgraph.edges(data=True)],
        meta=meta or {},
    )


def get_graph_overview(
    G: nx.DiGraph,
    *,
    node_type: Optional[str] = None,
    limit: int = 200,
) -> GraphResponse:
    selected_nodes: list[str] = []
    for node_id, data in G.nodes(data=True):
        if node_type and data.get("node_type") != node_type:
            continue
        selected_nodes.append(str(node_id))
        if len(selected_nodes) >= limit:
            break

    return _subgraph_response(
        G,
        selected_nodes,
        meta={
            "limit": limit,
            "node_type": node_type,
            "returned_nodes": len(selected_nodes),
        },
    )


def get_node_neighbourhood(
    G: nx.DiGraph,
    node_id: str,
    *,
    depth: int = 1,
    limit: int = 200,
) -> GraphResponse:
    if node_id not in G:
        raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found")

    visited = {node_id}
    queue = deque([(node_id, 0)])

    while queue and len(visited) < limit:
        current, level = queue.popleft()
        if level >= depth:
            continue
        neighbours = set(G.successors(current)) | set(G.predecessors(current))
        for neighbour in neighbours:
            if neighbour in visited:
                continue
            visited.add(str(neighbour))
            queue.append((str(neighbour), level + 1))
            if len(visited) >= limit:
                break

    return _subgraph_response(
        G,
        visited,
        meta={"root": node_id, "depth": depth, "returned_nodes": len(visited)},
    )


def get_node_detail(G: nx.DiGraph, node_id: str) -> GraphNodeDetailResponse:
    if node_id not in G:
        raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found")

    return GraphNodeDetailResponse(
        node=_node_to_model(node_id, G.nodes[node_id]),
        incoming=[_edge_to_model(src, dst, data) for src, dst, data in G.in_edges(node_id, data=True)],
        outgoing=[_edge_to_model(src, dst, data) for src, dst, data in G.out_edges(node_id, data=True)],
        meta={"in_degree": G.in_degree(node_id), "out_degree": G.out_degree(node_id)},
    )


def search_nodes(
    G: nx.DiGraph,
    query: str,
    *,
    node_type: Optional[str] = None,
    limit: int = 25,
) -> GraphSearchResponse:
    needle = query.strip().lower()
    matches: list[Node] = []

    for node_id, data in G.nodes(data=True):
        if node_type and data.get("node_type") != node_type:
            continue

        haystacks = [str(node_id), _label_for_node(str(node_id), data)]
        haystacks.extend(str(value) for value in data.values() if value not in (None, ""))
        if needle in " ".join(haystacks).lower():
            matches.append(_node_to_model(str(node_id), data))
            if len(matches) >= limit:
                break

    return GraphSearchResponse(query=query, total=len(matches), items=matches)


def trace_billing_subgraph(G: nx.DiGraph, billing_doc_id: str) -> GraphResponse:
    if billing_doc_id not in G:
        raise HTTPException(status_code=404, detail=f"Billing document '{billing_doc_id}' not found")

    node_ids = {billing_doc_id}
    delivery_ids = {src for src, _, data in G.in_edges(billing_doc_id, data=True) if data.get("edge_type") == "BILLED_AS"}
    journal_ids = {dst for _, dst, data in G.out_edges(billing_doc_id, data=True) if data.get("edge_type") == "POSTED_TO"}
    payment_ids = {
        dst
        for journal_id in journal_ids
        for _, dst, data in G.out_edges(journal_id, data=True)
        if data.get("edge_type") == "CLEARED_BY"
    }
    sales_order_ids = {
        src
        for delivery_id in delivery_ids
        for src, _, data in G.in_edges(delivery_id, data=True)
        if data.get("edge_type") == "FULFILLED_BY"
    }

    node_ids.update(str(node_id) for node_id in delivery_ids | journal_ids | payment_ids | sales_order_ids)

    return _subgraph_response(
        G,
        node_ids,
        meta={
            "root_billing_document": billing_doc_id,
            "sales_orders": len(sales_order_ids),
            "deliveries": len(delivery_ids),
            "journals": len(journal_ids),
            "payments": len(payment_ids),
        },
    )


def get_runtime_info(runtime: DataRuntime) -> RuntimeInfoResponse:
    return RuntimeInfoResponse(
        data_dir=str(runtime.data_dir),
        tables=runtime.table_names,
        views=runtime.view_names,
        graph_nodes=runtime.graph.number_of_nodes(),
        graph_edges=runtime.graph.number_of_edges(),
    )
