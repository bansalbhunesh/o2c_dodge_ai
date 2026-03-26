"""
app/routes/invoices.py
=======================
Open invoice endpoints.
"""

import csv
import io
import logging
import time
from collections import defaultdict
from dataclasses import asdict
from typing import Literal, Optional

import networkx as nx
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse, StreamingResponse

from app.core.graph_state import get_graph_dep
from app.middleware.request_id import get_request_id
from app.models.invoice_summary import InvoiceGroupSummary, InvoiceSummaryResponse
from app.models.invoices import OpenInvoiceItem, OpenInvoicesResponse
from app.services.invoice_service import get_open_invoices_cached, invalidate_invoice_cache
from queries import OpenInvoice

logger = logging.getLogger(__name__)
router = APIRouter()

ALLOWED_FIELDS: frozenset[str] = frozenset(
    {
        "journal_id",
        "company_code",
        "fiscal_year",
        "accounting_document",
        "posted_amount",
        "currency",
        "posting_date",
        "customer",
        "billing_doc_id",
        "billing_amount",
        "billing_date",
        "billing_type",
    }
)

_SORTABLE_FIELDS: dict[str, str] = {
    "posting_date": "posting_date",
    "posted_amount": "posted_amount",
    "customer": "customer",
    "billing_date": "billing_date",
}

_CSV_COLUMNS = [
    "journal_id",
    "company_code",
    "fiscal_year",
    "accounting_document",
    "posted_amount",
    "currency",
    "posting_date",
    "customer",
    "billing_doc_id",
    "billing_amount",
    "billing_date",
    "billing_type",
]

_MAX_LIMIT = 200


def _parse_fields(fields_param: Optional[str]) -> Optional[frozenset[str]]:
    if not fields_param:
        return None
    requested = {field.strip() for field in fields_param.split(",") if field.strip()}
    return frozenset(requested & ALLOWED_FIELDS) or None


def _apply_fields(items: list[OpenInvoiceItem], fields: Optional[frozenset[str]]) -> list:
    if fields is None:
        return items
    return [{field: getattr(item, field) for field in fields} for item in items]


def _validate_dates(posted_after: Optional[str], posted_before: Optional[str]) -> None:
    from datetime import date

    def _parse(value: str, param: str) -> date:
        try:
            return date.fromisoformat(value)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid date format for '{param}': '{value}'. Expected YYYY-MM-DD.",
            ) from exc

    after = _parse(posted_after, "posted_after") if posted_after else None
    before = _parse(posted_before, "posted_before") if posted_before else None

    if after and before and after > before:
        raise HTTPException(
            status_code=400,
            detail=(
                f"'posted_after' ({posted_after}) must not be later than "
                f"'posted_before' ({posted_before})."
            ),
        )


def _apply_filters(
    invoices: list[OpenInvoice],
    company_code: Optional[str],
    customer: Optional[str],
    posted_after: Optional[str],
    posted_before: Optional[str],
) -> list[OpenInvoice]:
    result = invoices
    if company_code:
        result = [invoice for invoice in result if invoice.company_code == company_code]
    if customer:
        result = [invoice for invoice in result if invoice.customer == customer]
    if posted_after:
        result = [invoice for invoice in result if invoice.posting_date >= posted_after]
    if posted_before:
        result = [invoice for invoice in result if invoice.posting_date <= posted_before]
    return result


def _apply_sort(invoices: list[OpenInvoice], sort_by: str, sort_order: str) -> list[OpenInvoice]:
    field = _SORTABLE_FIELDS[sort_by]
    reverse = sort_order == "desc"
    numeric = field in {"posted_amount", "billing_amount"}

    def sort_key(invoice: OpenInvoice):
        value = getattr(invoice, field)
        is_null = value is None
        if numeric:
            return (is_null, float(value) if value is not None else 0.0)
        return (is_null, value or "")

    return sorted(invoices, key=sort_key, reverse=reverse)


def _build_summary(invoices: list[OpenInvoice]) -> InvoiceSummaryResponse:
    def to_float(value) -> float:
        try:
            return float(value) if value is not None else 0.0
        except (TypeError, ValueError):
            return 0.0

    by_company: dict[str, list] = defaultdict(lambda: [0, 0.0, 0.0, set()])
    by_customer: dict[str, list] = defaultdict(lambda: [0, 0.0, 0.0, set()])
    total_posted = 0.0
    total_billing = 0.0
    all_currencies: set[str] = set()

    for invoice in invoices:
        posted = to_float(invoice.posted_amount)
        billing = to_float(invoice.billing_amount)
        currency = invoice.currency or "UNKNOWN"

        total_posted += posted
        total_billing += billing
        all_currencies.add(currency)

        for bucket in (by_company[invoice.company_code], by_customer[invoice.customer]):
            bucket[0] += 1
            bucket[1] += posted
            bucket[2] += billing
            bucket[3].add(currency)

    def to_group(acc: list) -> InvoiceGroupSummary:
        currencies = acc[3]
        return InvoiceGroupSummary(
            count=acc[0],
            total_posted_amount=round(acc[1], 2),
            total_billing_amount=round(acc[2], 2),
            currency=(
                next(iter(currencies)) if len(currencies) == 1
                else "MIXED" if len(currencies) > 1
                else ""
            ),
        )

    return InvoiceSummaryResponse(
        total_open=len(invoices),
        total_posted_amount=round(total_posted, 2),
        total_billing_amount=round(total_billing, 2),
        currency=(
            next(iter(all_currencies)) if len(all_currencies) == 1
            else "MIXED" if len(all_currencies) > 1
            else ""
        ),
        by_company={key: to_group(val) for key, val in sorted(by_company.items())},
        by_customer={key: to_group(val) for key, val in sorted(by_customer.items())},
    )


def _invoices_to_csv(invoices: list[OpenInvoice]) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=_CSV_COLUMNS)
    writer.writeheader()
    for invoice in invoices:
        row = {column: asdict(invoice).get(column) for column in _CSV_COLUMNS}
        writer.writerow({key: "" if value is None else value for key, value in row.items()})
    return buffer.getvalue()


@router.get(
    "/summary",
    response_model=InvoiceSummaryResponse,
    summary="Open invoices summary",
    description=(
        "Returns aggregate counts and amounts for open invoices, grouped by company code "
        "and customer. Accepts the same filters as /open."
    ),
)
def invoice_summary(
    response: Response,
    G: nx.DiGraph = Depends(get_graph_dep),
    company_code: Optional[str] = Query(default=None, description="Filter by company code"),
    customer: Optional[str] = Query(default=None, description="Filter by customer ID"),
    posted_after: Optional[str] = Query(default=None, description="Posted on or after (YYYY-MM-DD)"),
    posted_before: Optional[str] = Query(default=None, description="Posted on or before (YYYY-MM-DD)"),
) -> InvoiceSummaryResponse:
    t0 = time.monotonic()
    cache_hit = False
    total_open = 0
    try:
        _validate_dates(posted_after, posted_before)
        invoices, cache_hit = get_open_invoices_cached(G)
        invoices = _apply_filters(invoices, company_code, customer, posted_after, posted_before)
        summary = _build_summary(invoices)
        total_open = summary.total_open
        response.headers["X-Total-Count"] = str(summary.total_open)
        return summary
    finally:
        logger.info(
            "invoice.summary",
            extra={
                "company_code": company_code,
                "customer": customer,
                "posted_after": posted_after,
                "posted_before": posted_before,
                "total_open": total_open,
                "cache_hit": cache_hit,
                "duration_ms": round((time.monotonic() - t0) * 1000, 2),
                "request_id": get_request_id(),
            },
        )


@router.get(
    "/open/export",
    summary="Export open invoices",
    description=(
        "Exports all matching open invoices with the same filters as /open. "
        "Pagination is skipped. Use `?format=csv` or `?format=json`."
    ),
)
def export_open_invoices(
    G: nx.DiGraph = Depends(get_graph_dep),
    company_code: Optional[str] = Query(default=None, description="Filter by company code"),
    customer: Optional[str] = Query(default=None, description="Filter by customer ID"),
    posted_after: Optional[str] = Query(default=None, description="Posted on or after (YYYY-MM-DD)"),
    posted_before: Optional[str] = Query(default=None, description="Posted on or before (YYYY-MM-DD)"),
    fmt: Literal["csv", "json"] = Query(default="csv", alias="format"),
):
    t0 = time.monotonic()
    cache_hit = False
    total = 0
    try:
        _validate_dates(posted_after, posted_before)
        invoices, cache_hit = get_open_invoices_cached(G)
        invoices = _apply_filters(invoices, company_code, customer, posted_after, posted_before)
        total = len(invoices)
        headers = {"X-Total-Count": str(total)}
        if fmt == "json":
            return JSONResponse(
                content={"total": total, "invoices": [asdict(invoice) for invoice in invoices]},
                headers=headers,
            )
        csv_text = _invoices_to_csv(invoices)
        headers["Content-Disposition"] = 'attachment; filename="open_invoices.csv"'
        return StreamingResponse(
            iter([csv_text]),
            media_type="text/csv; charset=utf-8",
            headers=headers,
        )
    finally:
        logger.info(
            "invoice.export",
            extra={
                "company_code": company_code,
                "customer": customer,
                "posted_after": posted_after,
                "posted_before": posted_before,
                "format": fmt,
                "returned": total,
                "cache_hit": cache_hit,
                "duration_ms": round((time.monotonic() - t0) * 1000, 2),
                "request_id": get_request_id(),
            },
        )


@router.get(
    "/open",
    response_model=OpenInvoicesResponse,
    summary="List open invoices",
    description=(
        "Returns journal entries not yet cleared by a payment, with the related billing "
        "document attached where available.\n\n"
        "Example requests:\n"
        "- `GET /api/v1/invoices/open`\n"
        "- `?company_code=ABCD`\n"
        "- `?customer=320000083`\n"
        "- `?posted_after=2025-04-01&posted_before=2025-04-30`\n"
        "- `?sort_by=posted_amount&sort_order=desc`\n"
        "- `?limit=10&offset=20`\n"
        "- `?fields=customer,posted_amount,posting_date`"
    ),
)
def open_invoices(
    response: Response,
    G: nx.DiGraph = Depends(get_graph_dep),
    company_code: Optional[str] = Query(
        default=None,
        description="Filter by company code",
        examples=["ABCD"],
    ),
    customer: Optional[str] = Query(
        default=None,
        description="Filter by customer ID",
        examples=["320000083"],
    ),
    posted_after: Optional[str] = Query(
        default=None,
        description="Posted on or after (YYYY-MM-DD)",
        examples=["2025-04-01"],
    ),
    posted_before: Optional[str] = Query(
        default=None,
        description="Posted on or before (YYYY-MM-DD)",
        examples=["2025-04-30"],
    ),
    sort_by: Literal["posting_date", "posted_amount", "customer", "billing_date"] = Query(
        default="posting_date",
        description="Field to sort by",
    ),
    sort_order: Literal["asc", "desc"] = Query(default="asc", description="Sort direction"),
    limit: int = Query(default=50, ge=1, le=_MAX_LIMIT, description=f"Page size (1-{_MAX_LIMIT}, default 50)"),
    offset: int = Query(default=0, ge=0, description="Number of records to skip"),
    fields: Optional[str] = Query(
        default=None,
        description=(
            "Comma-separated list of fields to include in each invoice object. "
            f"Allowed: {', '.join(sorted(ALLOWED_FIELDS))}."
        ),
        examples=["customer,posted_amount,posting_date"],
    ),
):
    t0 = time.monotonic()
    cache_hit = False
    total = 0
    returned = 0
    try:
        _validate_dates(posted_after, posted_before)
        invoices, cache_hit = get_open_invoices_cached(G)
        invoices = _apply_filters(invoices, company_code, customer, posted_after, posted_before)
        invoices = _apply_sort(invoices, sort_by, sort_order)

        total = len(invoices)
        page = invoices[offset : offset + limit]
        has_more = offset + limit < total
        next_offset = offset + limit if has_more else None
        returned = len(page)
        response.headers["X-Total-Count"] = str(total)

        models = [OpenInvoiceItem(**asdict(invoice)) for invoice in page]
        selected_fields = _parse_fields(fields)
        if selected_fields is not None:
            return JSONResponse(
                content={
                    "total": total,
                    "limit": limit,
                    "offset": offset,
                    "has_more": has_more,
                    "next_offset": next_offset,
                    "invoices": _apply_fields(models, selected_fields),
                },
                headers={"X-Total-Count": str(total)},
            )

        return OpenInvoicesResponse(
            total=total,
            limit=limit,
            offset=offset,
            has_more=has_more,
            next_offset=next_offset,
            invoices=models,
        )
    finally:
        logger.info(
            "invoice.open",
            extra={
                "company_code": company_code,
                "customer": customer,
                "posted_after": posted_after,
                "posted_before": posted_before,
                "total_matched": total,
                "returned": returned,
                "sort_by": sort_by,
                "sort_order": sort_order,
                "limit": limit,
                "offset": offset,
                "cache_hit": cache_hit,
                "duration_ms": round((time.monotonic() - t0) * 1000, 2),
                "request_id": get_request_id(),
            },
        )


@router.post(
    "/cache/clear",
    summary="Invalidate the open invoices cache",
    description=(
        "Forces the next call to /open, /summary, or /open/export to recompute from the graph."
    ),
)
def clear_invoice_cache() -> dict:
    invalidate_invoice_cache()
    return {"cleared": True}
