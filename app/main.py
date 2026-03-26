from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.core.config import settings
from app.core.graph_state import lifespan as graph_lifespan
from app.core.logging_config import configure_logging
from app.middleware.request_id import RequestIDMiddleware
from app.routes import billing, gaps, graph, health, invoices, query, ui

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    async with graph_lifespan(app):
        yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Business data exploration via graph APIs",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(RequestIDMiddleware)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

app.include_router(ui.router)
app.include_router(health.router, prefix="/api/v1", tags=["health"])
app.include_router(graph.router, prefix="/api/v1/graph", tags=["graph"])
app.include_router(query.router, prefix="/api/v1/query", tags=["query"])
app.include_router(billing.router, prefix="/api/v1/billing", tags=["billing"])
app.include_router(invoices.router, prefix="/api/v1/invoices", tags=["invoices"])
app.include_router(gaps.router, prefix="/api/v1/gaps", tags=["gaps"])
