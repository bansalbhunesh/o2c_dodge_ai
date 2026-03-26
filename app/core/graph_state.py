"""
app/core/graph_state.py
========================
Owns the shared application data runtime for the lifetime of the process.
"""

from contextlib import asynccontextmanager
from typing import AsyncGenerator

import duckdb
import networkx as nx
from fastapi import FastAPI

from app.core.config import settings
from app.services.data_bootstrap import resolve_data_dir
from app.services.data_runtime import DataRuntime, build_data_runtime

_runtime: DataRuntime | None = None


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    global _runtime
    data_dir = resolve_data_dir(settings.O2C_DATA_DIR, settings.O2C_DATA_URL)
    print(f"[startup] Building O2C graph from {data_dir} ...")
    _runtime = build_data_runtime(data_dir)
    print(
        f"[startup] Graph ready: {_runtime.graph.number_of_nodes()} nodes, "
        f"{_runtime.graph.number_of_edges()} edges"
    )
    print(
        f"[startup] DuckDB ready: {len(_runtime.table_names)} tables, "
        f"{len(_runtime.view_names)} views"
    )
    yield


def get_runtime_dep() -> DataRuntime:
    if _runtime is None:
        raise RuntimeError("Data runtime not initialised - lifespan may not have run")
    return _runtime


def get_graph_dep() -> nx.DiGraph:
    return get_runtime_dep().graph


def get_duckdb_dep() -> duckdb.DuckDBPyConnection:
    return get_runtime_dep().duckdb_conn
