"""
app/routes/gaps.py
==================
Process gap report endpoint.
"""

from dataclasses import asdict

import networkx as nx
from fastapi import APIRouter, Depends

from app.core.graph_state import get_graph_dep
from app.models.gaps import GapReportResponse, ProcessGapItem
from queries import find_process_gaps

router = APIRouter()


@router.get(
    "/",
    response_model=GapReportResponse,
    summary="Process gap report",
    description=(
        "Scans the O2C graph and returns nodes where the expected next step is missing: "
        "sales orders with no delivery, deliveries with no billing doc, and billing docs "
        "not yet posted to FI. Results within each group are sorted oldest date first."
    ),
)
def gap_report(G: nx.DiGraph = Depends(get_graph_dep)) -> GapReportResponse:
    report = find_process_gaps(G)
    return GapReportResponse(
        total=report.total,
        no_delivery=[ProcessGapItem(**asdict(g)) for g in report.no_delivery],
        no_billing=[ProcessGapItem(**asdict(g)) for g in report.no_billing],
        no_journal=[ProcessGapItem(**asdict(g)) for g in report.no_journal],
    )
