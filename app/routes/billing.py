"""
app/routes/billing.py
======================
Billing-to-payment trace endpoint.
"""

from dataclasses import asdict

import networkx as nx
from fastapi import APIRouter, Depends, HTTPException

from app.core.graph_state import get_graph_dep
from app.models.billing import BillingTraceResponse
from queries import PaymentStatus, trace_billing_to_payment

router = APIRouter()


@router.get(
    "/{billing_doc_id}",
    response_model=BillingTraceResponse,
    summary="Trace a billing document to payment",
    description=(
        "Follow the chain billing_doc -> journal_entry -> payment and return each step "
        "with its key fields. The `status` field tells you exactly where the chain stops: "
        "`PAID`, `OPEN`, `NOT_POSTED`, or `BILLING_DOC_NOT_FOUND`."
    ),
)
def trace_billing(
    billing_doc_id: str,
    G: nx.DiGraph = Depends(get_graph_dep),
) -> BillingTraceResponse:
    result = trace_billing_to_payment(G, billing_doc_id)

    if result.status == PaymentStatus.BILLING_DOC_NOT_FOUND:
        raise HTTPException(status_code=404, detail=f"Billing document '{billing_doc_id}' not found")

    return BillingTraceResponse(**asdict(result))
