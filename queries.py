"""
queries.py — Graph queries for the SAP O2C graph
=================================================
Each function takes a built NetworkX graph and returns a plain dataclass
so results are easy to print, serialize, or pass to an API layer later.

Current queries
---------------
  trace_billing_to_payment(G, billing_doc_id)
      Follow billing_doc → journal_entry → payment and report exactly
      where the chain stops if something is missing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

import networkx as nx


# ── Result types ──────────────────────────────────────────────────────────────

class PaymentStatus(str, Enum):
    PAID            = "PAID"             # full chain intact
    OPEN            = "OPEN"             # journal entry exists, not yet cleared
    NOT_POSTED      = "NOT_POSTED"       # no journal entry at all
    BILLING_DOC_NOT_FOUND = "BILLING_DOC_NOT_FOUND"


@dataclass
class BillingTraceResult:
    # Input
    billing_doc_id: str

    # Overall verdict
    status: PaymentStatus

    # Billing doc fields (None if doc not found)
    billing_amount:   Optional[float]  = None
    billing_currency: Optional[str]    = None
    billing_date:     Optional[str]    = None
    company_code:     Optional[str]    = None

    # Journal entry fields (None if not posted)
    journal_id:       Optional[str]    = None
    journal_posted_date: Optional[str] = None
    journal_amount:   Optional[float]  = None
    journal_gl_account: Optional[str]  = None

    # Payment fields (None if not cleared)
    payment_id:       Optional[str]    = None
    payment_amount:   Optional[float]  = None
    payment_currency: Optional[str]    = None
    clearing_date:    Optional[str]    = None

    def display(self) -> None:
        """Print a human-readable trace."""
        STATUS_LABEL = {
            PaymentStatus.PAID:       "✓  PAID",
            PaymentStatus.OPEN:       "◑  OPEN — journal posted, awaiting payment",
            PaymentStatus.NOT_POSTED: "✗  NOT POSTED — no journal entry found",
            PaymentStatus.BILLING_DOC_NOT_FOUND: "✗  BILLING DOC NOT FOUND",
        }

        print(f"\n{'─'*56}")
        print(f"  Billing document  : {self.billing_doc_id}")
        print(f"  Status            : {STATUS_LABEL[self.status]}")
        print(f"{'─'*56}")

        if self.status == PaymentStatus.BILLING_DOC_NOT_FOUND:
            return

        print(f"  [billing_doc]  {self.billing_doc_id}")
        print(f"    amount        : {self.billing_amount} {self.billing_currency or ''}")
        print(f"    billing date  : {self.billing_date or '—'}")
        print(f"    company code  : {self.company_code or '—'}")

        if self.status == PaymentStatus.NOT_POSTED:
            print(f"\n  ✗  No POSTED_TO edge — journal entry not found")
            return

        print(f"\n  --POSTED_TO-->")
        print(f"  [journal_entry]  {self.journal_id}")
        print(f"    posted date   : {self.journal_posted_date or '—'}")
        print(f"    amount        : {self.journal_amount}")
        print(f"    GL account    : {self.journal_gl_account or '—'}")

        if self.status == PaymentStatus.OPEN:
            print(f"\n  ◑  No CLEARED_BY edge — payment not yet received")
            return

        print(f"\n  --CLEARED_BY-->")
        print(f"  [payment]  {self.payment_id}")
        print(f"    amount        : {self.payment_amount} {self.payment_currency or ''}")
        print(f"    clearing date : {self.clearing_date or '—'}")


# ── Query ─────────────────────────────────────────────────────────────────────

def trace_billing_to_payment(
    G: nx.DiGraph,
    billing_doc_id: str,
) -> BillingTraceResult:
    """
    Follow billing_doc → journal_entry → payment and return a
    BillingTraceResult describing every step and where the chain stops.

    Parameters
    ----------
    G             : the graph returned by build_graph()
    billing_doc_id: the billingDocument value (e.g. "90504248")

    Returns
    -------
    BillingTraceResult with status and all available fields populated
    """
    billing_doc_id = str(billing_doc_id)

    # ── Step 0: billing doc must exist ───────────────────────────────────────
    if billing_doc_id not in G:
        return BillingTraceResult(
            billing_doc_id=billing_doc_id,
            status=PaymentStatus.BILLING_DOC_NOT_FOUND,
        )

    bd = G.nodes[billing_doc_id]
    result = BillingTraceResult(
        billing_doc_id=billing_doc_id,
        status=PaymentStatus.NOT_POSTED,   # default; upgraded below
        billing_amount=bd.get("total_net_amount"),
        billing_currency=bd.get("currency"),
        billing_date=bd.get("billing_date"),
        company_code=bd.get("company_code"),
    )

    # ── Step 1: billing → journal via POSTED_TO ───────────────────────────────
    journal_neighbours = [
        (nb, ed)
        for _, nb, ed in G.out_edges(billing_doc_id, data=True)
        if ed["edge_type"] == "POSTED_TO"
    ]
    if not journal_neighbours:
        return result   # status stays NOT_POSTED

    journal_id, _ = journal_neighbours[0]
    jn = G.nodes[journal_id]

    result.journal_id          = journal_id
    result.journal_posted_date = jn.get("posting_date")
    result.journal_amount      = jn.get("amount")
    result.journal_gl_account  = jn.get("gl_account")
    result.status              = PaymentStatus.OPEN   # upgrade; cleared below

    # ── Step 2: journal → payment via CLEARED_BY ─────────────────────────────
    payment_neighbours = [
        (nb, ed)
        for _, nb, ed in G.out_edges(journal_id, data=True)
        if ed["edge_type"] == "CLEARED_BY"
    ]
    if not payment_neighbours:
        return result   # status stays OPEN

    payment_id, cleared_edge = payment_neighbours[0]
    pn = G.nodes[payment_id]

    result.payment_id       = payment_id
    result.payment_amount   = pn.get("amount")
    result.payment_currency = pn.get("currency")
    result.clearing_date    = cleared_edge.get("clearing_date") or pn.get("clearing_date")
    result.status           = PaymentStatus.PAID

    return result


# ── Open invoices query ───────────────────────────────────────────────────────

@dataclass
class OpenInvoice:
    # Journal entry (the receivable side)
    journal_id:          str
    company_code:        str
    fiscal_year:         str
    accounting_document: str
    posted_amount:       Optional[float]
    currency:            str
    posting_date:        str
    customer:            str

    # Billing doc (attached if a POSTED_TO predecessor exists)
    billing_doc_id:      Optional[str]  = None
    billing_amount:      Optional[float] = None
    billing_date:        Optional[str]  = None
    billing_type:        Optional[str]  = None


def _clean(value) -> str:
    """Return empty string for None, 'nan', or blank — avoids 'nan' strings leaking out."""
    s = str(value) if value is not None else ""
    return "" if s.lower() in ("nan", "none", "") else s


def get_open_invoices(G: nx.DiGraph) -> list[OpenInvoice]:
    """
    Return all journal entries where is_cleared is False, with the
    related billing document attached where available.

    A journal entry is 'open' when:
      - is_cleared = False  (set at node-build time from clearingDate)

    The billing document is found by walking backwards along the
    POSTED_TO edge: billing_doc --POSTED_TO--> journal_entry.

    Returns
    -------
    List of OpenInvoice, sorted by posting_date ascending (oldest first).
    """
    results: list[OpenInvoice] = []

    for node_id, data in G.nodes(data=True):
        if data.get("node_type") != "journal_entry":
            continue
        if data.get("is_cleared"):
            continue

        # Walk backwards: who posted to this journal entry?
        billing_doc_id    = None
        billing_amount    = None
        billing_date      = None
        billing_type      = None

        for predecessor in G.predecessors(node_id):
            edge = G.edges[predecessor, node_id]
            if edge.get("edge_type") == "POSTED_TO":
                bd = G.nodes[predecessor]
                billing_doc_id = predecessor
                billing_amount = bd.get("total_net_amount")
                billing_date   = _clean(bd.get("billing_date"))
                billing_type   = _clean(bd.get("billing_type"))
                break  # billing docs have at most one journal entry

        results.append(OpenInvoice(
            journal_id           = node_id,
            company_code         = _clean(data.get("company_code")),
            fiscal_year          = _clean(data.get("fiscal_year")),
            accounting_document  = _clean(data.get("accounting_document")),
            posted_amount        = data.get("amount"),
            currency             = _clean(data.get("currency")),
            posting_date         = _clean(data.get("posting_date")),
            customer             = _clean(data.get("customer")),
            billing_doc_id       = billing_doc_id,
            billing_amount       = billing_amount,
            billing_date         = billing_date,
            billing_type         = billing_type,
        ))

    results.sort(key=lambda r: r.posting_date)
    return results


def display_open_invoices(invoices: list[OpenInvoice]) -> None:
    """Print open invoices as a compact table."""
    if not invoices:
        print("  No open invoices found.")
        return

    print(f"\n  {'JOURNAL ENTRY':<32}  {'BILLING DOC':<14}  {'AMOUNT':>10}  {'CCY'}  {'POSTED':<12}  CUSTOMER")
    print(f"  {'─'*32}  {'─'*14}  {'─'*10}  {'─'*3}  {'─'*12}  {'─'*12}")
    for inv in invoices:
        amount_str  = f"{float(inv.posted_amount):,.2f}" if inv.posted_amount is not None else "—"
        billing_str = inv.billing_doc_id or "— (no billing doc)"
        posted      = inv.posting_date[:10] if inv.posting_date else "—"
        print(
            f"  {inv.journal_id:<32}  {billing_str:<14}  {amount_str:>10}"
            f"  {inv.currency:<3}  {posted:<12}  {inv.customer}"
        )
    print(f"\n  Total open: {len(invoices)}")


# ── Process gap detection ─────────────────────────────────────────────────────

class GapType(str, Enum):
    NO_DELIVERY    = "NO_DELIVERY"     # sales_order  → (missing) delivery
    NO_BILLING     = "NO_BILLING"      # delivery     → (missing) billing_doc
    NO_JOURNAL     = "NO_JOURNAL"      # billing_doc  → (missing) journal_entry


@dataclass
class ProcessGap:
    gap_type:    GapType
    node_id:     str        # the node where the chain breaks
    node_type:   str        # redundant but handy for display / filtering
    amount:      Optional[float]
    currency:    str
    date:        str        # creation or billing date, whichever is relevant
    status_hint: str        # SAP status code that explains the gap, if present


@dataclass
class GapReport:
    no_delivery: list[ProcessGap] = field(default_factory=list)
    no_billing:  list[ProcessGap] = field(default_factory=list)
    no_journal:  list[ProcessGap] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.no_delivery) + len(self.no_billing) + len(self.no_journal)

    def all_gaps(self) -> list[ProcessGap]:
        return self.no_delivery + self.no_billing + self.no_journal


def _out_edge_types(G: nx.DiGraph, node_id: str) -> set[str]:
    return {ed["edge_type"] for _, _, ed in G.out_edges(node_id, data=True)}


def find_process_gaps(G: nx.DiGraph) -> GapReport:
    """
    Scan every node in the process chain and collect the ones where
    the expected next step is missing.

    Three gap types checked, in process order:

      NO_DELIVERY  — sales_order has no FULFILLED_BY out-edge
                     status_hint: overallDeliveryStatus + deliveryBlockReason

      NO_BILLING   — delivery has no BILLED_AS out-edge
                     status_hint: overallGoodsMovementStatus + headerBillingBlockReason

      NO_JOURNAL   — billing_doc (active) has no POSTED_TO out-edge
                     status_hint: billing_type (S1 = standard, useful to flag)

    Returns
    -------
    GapReport with three sorted lists, oldest date first within each group.
    """
    report = GapReport()

    for node_id, data in G.nodes(data=True):
        node_type    = data.get("node_type")
        out_edges    = _out_edge_types(G, node_id)

        # ── Gap 1: sales order with no delivery ──────────────────────────────
        if node_type == "sales_order" and "FULFILLED_BY" not in out_edges:
            # Collect the most useful hint: block reason takes precedence,
            # fall back to delivery status code
            hint = (
                _clean(data.get("delivery_block"))
                or _clean(data.get("delivery_status"))
            )
            report.no_delivery.append(ProcessGap(
                gap_type    = GapType.NO_DELIVERY,
                node_id     = node_id,
                node_type   = "sales_order",
                amount      = data.get("total_net_amount"),
                currency    = _clean(data.get("currency")),
                date        = _clean(data.get("creation_date"))[:10],
                status_hint = hint,
            ))

        # ── Gap 2: delivery with no billing doc ───────────────────────────────
        elif node_type == "delivery" and "BILLED_AS" not in out_edges:
            hint = (
                _clean(data.get("delivery_block"))
                or _clean(data.get("goods_movement_status"))
                or _clean(data.get("picking_status"))
            )
            report.no_billing.append(ProcessGap(
                gap_type    = GapType.NO_BILLING,
                node_id     = node_id,
                node_type   = "delivery",
                amount      = None,   # delivery header carries no amount
                currency    = "",
                date        = _clean(data.get("creation_date"))[:10],
                status_hint = hint,
            ))

        # ── Gap 3: active billing doc with no journal entry ───────────────────
        elif node_type == "billing_doc" and "POSTED_TO" not in out_edges:
            report.no_journal.append(ProcessGap(
                gap_type    = GapType.NO_JOURNAL,
                node_id     = node_id,
                node_type   = "billing_doc",
                amount      = data.get("total_net_amount"),
                currency    = _clean(data.get("currency")),
                date        = _clean(data.get("billing_date"))[:10],
                status_hint = _clean(data.get("billing_type")),
            ))

    # Sort each group by date ascending — oldest unresolved first
    for group in (report.no_delivery, report.no_billing, report.no_journal):
        group.sort(key=lambda g: g.date)

    return report


def display_gap_report(report: GapReport) -> None:
    """Print the gap report as three labelled sections."""
    sections = [
        ("NO DELIVERY  — sales orders with no delivery",  report.no_delivery,  "ORDER",    "AMOUNT"),
        ("NO BILLING   — deliveries with no billing doc", report.no_billing,   "DELIVERY", "AMOUNT"),
        ("NO JOURNAL   — billing docs not posted to FI",  report.no_journal,   "BILLING",  "AMOUNT"),
    ]

    for title, gaps, id_label, amount_label in sections:
        print(f"\n  {'─'*60}")
        print(f"  {title}  ({len(gaps)})")
        print(f"  {'─'*60}")
        if not gaps:
            print("  None.")
            continue
        print(f"  {id_label:<14}  {'DATE':<12}  {amount_label:>10}  {'CCY':<4}  HINT")
        print(f"  {'─'*14}  {'─'*12}  {'─'*10}  {'─'*4}  {'─'*14}")
        for g in gaps:
            amt = f"{float(g.amount):,.2f}" if g.amount is not None else "—"
            print(f"  {g.node_id:<14}  {g.date:<12}  {amt:>10}  {g.currency:<4}  {g.status_hint or '—'}")

    print(f"\n  Total gaps: {report.total}  "
          f"(no_delivery={len(report.no_delivery)}, "
          f"no_billing={len(report.no_billing)}, "
          f"no_journal={len(report.no_journal)})")


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    sys.path.insert(0, ".")
    from graph_builder import build_graph

    data_dir = sys.argv[1] if len(sys.argv) > 1 else "data"
    G = build_graph(data_dir)

    # ── trace_billing_to_payment: all four cases ──────────────────────────────
    test_ids = {
        "full chain":       "91150083",  # billing → journal → payment
        "journal only":     "90504248",  # billing → journal, no payment yet
        "no journal entry": "91150153",  # billing exists, nothing posted
        "does not exist":   "00000000",  # not in graph at all
    }

    for label, billing_id in test_ids.items():
        print(f"\n{'='*56}")
        print(f"  Case: {label}")
        result = trace_billing_to_payment(G, billing_id)
        result.display()

    # ── find_process_gaps ─────────────────────────────────────────────────────
    print(f"\n\n{'='*56}")
    print(f"  Process gap report")
    print(f"{'='*56}")
    report = find_process_gaps(G)
    display_gap_report(report)
