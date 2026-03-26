"""
graph_builder.py — SAP O2C Graph Builder
=========================================
Builds a NetworkX directed graph from the SAP Order-to-Cash dataset.

Node types
----------
  customer        id: customer field from business_partners
  sales_order     id: salesOrder
  delivery        id: deliveryDocument
  billing_doc     id: billingDocument   (active/non-cancelled only)
  journal_entry   id: "JNL|{companyCode}|{fiscalYear}|{accountingDocument}"
  payment         id: "PAY|{companyCode}|{fiscalYear}|{accountingDocument}"
  product         id: product

Edge types (directed: source → target)
---------------------------------------
  PLACED          customer        → sales_order
  CONTAINS        sales_order     → product        (via order items)
  FULFILLED_BY    sales_order     → delivery
  BILLED_AS       delivery        → billing_doc    (via billing items → referenceSdDocument)
  POSTED_TO       billing_doc     → journal_entry  (accountingDocument match)
  CLEARED_BY      journal_entry   → payment        (clearingAccountingDocument match)

Usage
-----
  from graph_builder import build_graph, print_summary
  G = build_graph("path/to/sap-o2c-data")
  print_summary(G)
"""

import json
from pathlib import Path

import networkx as nx
import pandas as pd


# ── Loader ────────────────────────────────────────────────────────────────────

def _load(data_dir: Path, entity: str) -> pd.DataFrame:
    """Merge all part-*.jsonl files for one entity into a single DataFrame."""
    files = sorted((data_dir / entity).glob("*.jsonl"))
    if not files:
        raise FileNotFoundError(f"No JSONL files found in {data_dir / entity}")
    rows = []
    for f in files:
        with open(f) as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
    df = pd.DataFrame(rows)
    # Normalise every string column: strip whitespace, treat empty string as NaN
    str_cols = df.select_dtypes(include=["object", "str"]).columns
    df[str_cols] = df[str_cols].apply(lambda s: s.str.strip().replace("", pd.NA))
    return df


def _node_id(prefix: str, *parts) -> str:
    """Build a stable, readable composite node ID."""
    return prefix + "|" + "|".join(str(p) for p in parts)


# ── Node builders ─────────────────────────────────────────────────────────────

def _add_customer_nodes(G: nx.DiGraph, data_dir: Path) -> None:
    """One node per business partner that has a customer number."""
    bp = _load(data_dir, "business_partners")
    # Only rows that represent a customer (customer field is populated)
    customers = bp[bp["customer"].notna()].copy()

    for _, row in customers.iterrows():
        node_id = str(row["customer"])
        G.add_node(
            node_id,
            node_type="customer",
            # Identity
            customer=str(row["customer"]),
            business_partner=str(row["businessPartner"]),
            # Display name: use org name for companies, full name for individuals
            name=row.get("organizationBpName1") or row.get("businessPartnerFullName") or "",
            # Useful attributes for later analysis
            industry=row.get("industry") or "",
            category=row.get("businessPartnerCategory") or "",
            is_blocked=bool(row.get("businessPartnerIsBlocked", False)),
        )


def _add_product_nodes(G: nx.DiGraph, data_dir: Path) -> None:
    """One node per product (master data)."""
    products = _load(data_dir, "products")

    # Pull in descriptions (English preferred, fallback to first available)
    desc_df = _load(data_dir, "product_descriptions")
    en_desc = (
        desc_df[desc_df["language"] == "E"]
        .drop_duplicates("product")
        .set_index("product")["productDescription"]
    )
    any_desc = (
        desc_df.drop_duplicates("product")
        .set_index("product")["productDescription"]
    )

    for _, row in products.iterrows():
        pid = str(row["product"])
        description = en_desc.get(pid) or any_desc.get(pid) or ""
        G.add_node(
            pid,
            node_type="product",
            product=pid,
            description=description,
            product_type=row.get("productType") or "",
            product_group=row.get("productGroup") or "",
            base_unit=row.get("baseUnit") or "",
            division=row.get("division") or "",
            is_deleted=bool(row.get("isMarkedForDeletion", False)),
        )


def _add_sales_order_nodes(G: nx.DiGraph, data_dir: Path) -> None:
    """One node per sales order header."""
    soh = _load(data_dir, "sales_order_headers")

    for _, row in soh.iterrows():
        node_id = str(row["salesOrder"])
        G.add_node(
            node_id,
            node_type="sales_order",
            sales_order=node_id,
            sold_to_party=str(row["soldToParty"]) if pd.notna(row.get("soldToParty")) else "",
            order_type=row.get("salesOrderType") or "",
            total_net_amount=row.get("totalNetAmount"),
            currency=row.get("transactionCurrency") or "",
            creation_date=str(row.get("creationDate") or ""),
            requested_delivery_date=str(row.get("requestedDeliveryDate") or ""),
            delivery_status=row.get("overallDeliveryStatus") or "",
            billing_status=row.get("overallOrdReltdBillgStatus") or "",
            delivery_block=row.get("deliveryBlockReason") or "",
            billing_block=row.get("headerBillingBlockReason") or "",
        )


def _add_delivery_nodes(G: nx.DiGraph, data_dir: Path) -> None:
    """One node per outbound delivery header."""
    odh = _load(data_dir, "outbound_delivery_headers")

    for _, row in odh.iterrows():
        node_id = str(row["deliveryDocument"])
        G.add_node(
            node_id,
            node_type="delivery",
            delivery_document=node_id,
            creation_date=str(row.get("creationDate") or ""),
            # actualGoodsMovementDate is 97% null — store it but don't rely on it
            goods_movement_date=str(row.get("actualGoodsMovementDate") or ""),
            picking_status=row.get("overallPickingStatus") or "",
            goods_movement_status=row.get("overallGoodsMovementStatus") or "",
            shipping_point=row.get("shippingPoint") or "",
            delivery_block=row.get("deliveryBlockReason") or "",
        )


def _add_billing_doc_nodes(G: nx.DiGraph, data_dir: Path) -> None:
    """
    One node per active (non-cancelled) billing document.
    Cancelled docs are skipped entirely to keep the graph clean.
    Returns the set of active accountingDocument values for use in edge building.
    """
    bdh = _load(data_dir, "billing_document_headers")
    active = bdh[bdh["billingDocumentIsCancelled"] == False].copy()

    for _, row in active.iterrows():
        node_id = str(row["billingDocument"])
        G.add_node(
            node_id,
            node_type="billing_doc",
            billing_document=node_id,
            billing_type=row.get("billingDocumentType") or "",
            billing_date=str(row.get("billingDocumentDate") or ""),
            total_net_amount=row.get("totalNetAmount"),
            currency=row.get("transactionCurrency") or "",
            company_code=str(row.get("companyCode") or ""),
            fiscal_year=str(row.get("fiscalYear") or ""),
            # accountingDocument is the key for the hop to journal_entry
            accounting_document=str(row.get("accountingDocument") or ""),
            sold_to_party=str(row.get("soldToParty") or ""),
        )


def _add_journal_entry_nodes(G: nx.DiGraph, data_dir: Path) -> None:
    """
    One node per journal entry item linked to accounts receivable.
    Composite node ID: JNL|{companyCode}|{fiscalYear}|{accountingDocument}
    """
    jnl = _load(data_dir, "journal_entry_items_accounts_receivable")

    for _, row in jnl.iterrows():
        node_id = _node_id("JNL", row["companyCode"], row["fiscalYear"], row["accountingDocument"])
        G.add_node(
            node_id,
            node_type="journal_entry",
            company_code=str(row["companyCode"]),
            fiscal_year=str(row["fiscalYear"]),
            accounting_document=str(row["accountingDocument"]),
            amount=row.get("amountInTransactionCurrency"),
            currency=row.get("transactionCurrency") or "",
            posting_date=str(row.get("postingDate") or ""),
            document_date=str(row.get("documentDate") or ""),
            gl_account=str(row.get("glAccount") or ""),
            customer=str(row.get("customer") or ""),
            # clearingDate being null means this invoice is still open
            clearing_date=str(row.get("clearingDate") or ""),
            clearing_accounting_document=str(row.get("clearingAccountingDocument") or ""),
            is_cleared=pd.notna(row.get("clearingDate")),
        )


def _add_payment_nodes(G: nx.DiGraph, data_dir: Path) -> None:
    """
    One node per payment (accounts receivable clearing entry).
    Composite node ID: PAY|{companyCode}|{fiscalYear}|{accountingDocument}

    The payments table contains two kinds of rows:
      - Real clearing documents: accountingDocument appears in
        journal.clearingAccountingDocument (9400635xxx range). These
        are the actual payment postings and get graph nodes.
      - Duplicate AR line items: accountingDocument matches the journal's
        own accountingDocument (9400000xxx range). These are redundant
        copies of the receivable side — no edge will ever point to them,
        so we skip them here.

    Filter: only load rows whose accountingDocument is referenced by
    at least one journal entry's clearingAccountingDocument.
    """
    pay = _load(data_dir, "payments_accounts_receivable")
    jnl = _load(data_dir, "journal_entry_items_accounts_receivable")

    # Build the set of accountingDocument values that journal entries
    # actually point to as clearing documents
    referenced_by_journal = set(
        jnl["clearingAccountingDocument"]
        .dropna()
        .astype(str)
        .str.strip()
    )

    # Keep only payment rows that are genuine clearing postings
    pay = pay[
        pay["accountingDocument"].astype(str).str.strip().isin(referenced_by_journal)
    ]

    for _, row in pay.iterrows():
        node_id = _node_id("PAY", row["companyCode"], row["fiscalYear"], row["accountingDocument"])
        G.add_node(
            node_id,
            node_type="payment",
            company_code=str(row["companyCode"]),
            fiscal_year=str(row["fiscalYear"]),
            accounting_document=str(row["accountingDocument"]),
            amount=row.get("amountInTransactionCurrency"),
            currency=row.get("transactionCurrency") or "",
            clearing_date=str(row.get("clearingDate") or ""),
            posting_date=str(row.get("postingDate") or ""),
            customer=str(row.get("customer") or ""),
            gl_account=str(row.get("glAccount") or ""),
        )


# ── Edge builders ─────────────────────────────────────────────────────────────

def _add_customer_to_order_edges(G: nx.DiGraph, data_dir: Path) -> None:
    """customer → sales_order  (PLACED)"""
    soh = _load(data_dir, "sales_order_headers")

    for _, row in soh.iterrows():
        customer_id = str(row["soldToParty"])
        order_id = str(row["salesOrder"])
        if customer_id in G and order_id in G:
            G.add_edge(customer_id, order_id, edge_type="PLACED")


def _add_order_to_product_edges(G: nx.DiGraph, data_dir: Path) -> None:
    """sales_order → product  (CONTAINS)  — one edge per distinct product per order."""
    soi = _load(data_dir, "sales_order_items")

    seen = set()
    for _, row in soi.iterrows():
        order_id = str(row["salesOrder"])
        product_id = str(row["material"])
        pair = (order_id, product_id)
        if pair in seen:
            continue
        seen.add(pair)

        if order_id in G and product_id in G:
            G.add_edge(
                order_id,
                product_id,
                edge_type="CONTAINS",
                quantity=row.get("requestedQuantity"),
                unit=row.get("requestedQuantityUnit") or "",
                net_amount=row.get("netAmount"),
                rejection_reason=row.get("salesDocumentRjcnReason") or "",
            )


def _add_order_to_delivery_edges(G: nx.DiGraph, data_dir: Path) -> None:
    """
    sales_order → delivery  (FULFILLED_BY)
    The join lives in delivery items: referenceSdDocument = salesOrder.
    One order can have multiple deliveries (partial shipments) — that's fine,
    we create one edge per delivery.
    """
    odi = _load(data_dir, "outbound_delivery_items")

    # One edge per (salesOrder, deliveryDocument) pair — items can repeat this
    seen = set()
    for _, row in odi.iterrows():
        order_id = str(row["referenceSdDocument"])
        delivery_id = str(row["deliveryDocument"])
        pair = (order_id, delivery_id)
        if pair in seen:
            continue
        seen.add(pair)

        if order_id in G and delivery_id in G:
            G.add_edge(order_id, delivery_id, edge_type="FULFILLED_BY")


def _add_delivery_to_billing_edges(G: nx.DiGraph, data_dir: Path) -> None:
    """
    delivery → billing_doc  (BILLED_AS)
    The join lives in billing items: referenceSdDocument = deliveryDocument.
    """
    bdi = _load(data_dir, "billing_document_items")

    seen = set()
    for _, row in bdi.iterrows():
        delivery_id = str(row["referenceSdDocument"])
        billing_id = str(row["billingDocument"])
        pair = (delivery_id, billing_id)
        if pair in seen:
            continue
        seen.add(pair)

        # Both ends must exist — billing_doc nodes are already filtered to active only
        if delivery_id in G and billing_id in G:
            G.add_edge(delivery_id, billing_id, edge_type="BILLED_AS")


def _add_billing_to_journal_edges(G: nx.DiGraph, data_dir: Path) -> None:
    """
    billing_doc → journal_entry  (POSTED_TO)
    Join: billing_document_headers.accountingDocument
          = journal_entry.accountingDocument
    """
    bdh = _load(data_dir, "billing_document_headers")
    jnl = _load(data_dir, "journal_entry_items_accounts_receivable")

    active_bdh = bdh[bdh["billingDocumentIsCancelled"] == False].copy()

    # Build a lookup: accountingDocument → journal node_id
    jnl_by_ac = {
        str(row["accountingDocument"]): _node_id("JNL", row["companyCode"], row["fiscalYear"], row["accountingDocument"])
        for _, row in jnl.iterrows()
    }

    for _, row in active_bdh.iterrows():
        billing_id = str(row["billingDocument"])
        ac_doc = str(row.get("accountingDocument") or "")
        journal_id = jnl_by_ac.get(ac_doc)

        if billing_id in G and journal_id and journal_id in G:
            G.add_edge(billing_id, journal_id, edge_type="POSTED_TO")


def _add_journal_to_payment_edges(G: nx.DiGraph, data_dir: Path) -> None:
    """
    journal_entry → payment  (CLEARED_BY)
    2-hop confirmation:
      journal.clearingAccountingDocument = payment.accountingDocument
    Only exists when the invoice has actually been paid.
    Open invoices (clearingAccountingDocument is blank) get no edge here —
    their is_cleared=False property is the signal instead.
    """
    jnl = _load(data_dir, "journal_entry_items_accounts_receivable")
    pay = _load(data_dir, "payments_accounts_receivable")

    # Build a lookup: accountingDocument → payment node_id
    pay_by_ac = {
        str(row["accountingDocument"]): _node_id("PAY", row["companyCode"], row["fiscalYear"], row["accountingDocument"])
        for _, row in pay.iterrows()
    }

    for _, row in jnl.iterrows():
        clearing_ac = str(row.get("clearingAccountingDocument") or "")
        if not clearing_ac:
            continue  # open invoice — no payment edge

        journal_id = _node_id("JNL", row["companyCode"], row["fiscalYear"], row["accountingDocument"])
        payment_id = pay_by_ac.get(clearing_ac)

        if journal_id in G and payment_id and payment_id in G:
            G.add_edge(
                journal_id,
                payment_id,
                edge_type="CLEARED_BY",
                clearing_date=str(row.get("clearingDate") or ""),
            )


# ── Main entry point ──────────────────────────────────────────────────────────

def build_graph(data_dir: str | Path) -> nx.DiGraph:
    """
    Build and return the full O2C graph.

    Parameters
    ----------
    data_dir : path to the extracted sap-o2c-data folder

    Returns
    -------
    nx.DiGraph with typed nodes and edges
    """
    data_dir = Path(data_dir)
    G = nx.DiGraph()

    print("Building nodes...")
    _add_customer_nodes(G, data_dir)
    print(f"  customers:      {sum(1 for n, d in G.nodes(data=True) if d['node_type'] == 'customer')}")

    _add_product_nodes(G, data_dir)
    print(f"  products:       {sum(1 for n, d in G.nodes(data=True) if d['node_type'] == 'product')}")

    _add_sales_order_nodes(G, data_dir)
    print(f"  sales orders:   {sum(1 for n, d in G.nodes(data=True) if d['node_type'] == 'sales_order')}")

    _add_delivery_nodes(G, data_dir)
    print(f"  deliveries:     {sum(1 for n, d in G.nodes(data=True) if d['node_type'] == 'delivery')}")

    _add_billing_doc_nodes(G, data_dir)
    print(f"  billing docs:   {sum(1 for n, d in G.nodes(data=True) if d['node_type'] == 'billing_doc')}")

    _add_journal_entry_nodes(G, data_dir)
    print(f"  journal entries:{sum(1 for n, d in G.nodes(data=True) if d['node_type'] == 'journal_entry')}")

    _add_payment_nodes(G, data_dir)
    print(f"  payments:       {sum(1 for n, d in G.nodes(data=True) if d['node_type'] == 'payment')}")

    print("\nBuilding edges...")
    _add_customer_to_order_edges(G, data_dir)
    _add_order_to_product_edges(G, data_dir)
    _add_order_to_delivery_edges(G, data_dir)
    _add_delivery_to_billing_edges(G, data_dir)
    _add_billing_to_journal_edges(G, data_dir)
    _add_journal_to_payment_edges(G, data_dir)

    edge_counts = {}
    for _, _, d in G.edges(data=True):
        t = d.get("edge_type", "UNKNOWN")
        edge_counts[t] = edge_counts.get(t, 0) + 1
    for edge_type, count in sorted(edge_counts.items()):
        print(f"  {edge_type:<20} {count}")

    return G


# ── Summary helper ────────────────────────────────────────────────────────────

def print_summary(G: nx.DiGraph) -> None:
    """Print node and edge counts, plus a few sanity checks."""
    print(f"\n{'='*50}")
    print(f"Graph: {G.number_of_nodes()} nodes, {G.number_of_edges()} edges")
    print(f"{'='*50}")

    print("\nNodes by type:")
    type_counts: dict[str, int] = {}
    for _, data in G.nodes(data=True):
        t = data.get("node_type", "unknown")
        type_counts[t] = type_counts.get(t, 0) + 1
    for node_type, count in sorted(type_counts.items()):
        print(f"  {node_type:<20} {count}")

    print("\nEdges by type:")
    edge_counts: dict[str, int] = {}
    for _, _, data in G.edges(data=True):
        t = data.get("edge_type", "unknown")
        edge_counts[t] = edge_counts.get(t, 0) + 1
    for edge_type, count in sorted(edge_counts.items()):
        print(f"  {edge_type:<20} {count}")

    # Sanity checks
    print("\nSanity checks:")
    isolated = list(nx.isolates(G))
    print(f"  Isolated nodes (no edges):  {len(isolated)}")
    if isolated:
        by_type: dict[str, int] = {}
        for n in isolated:
            t = G.nodes[n].get("node_type", "unknown")
            by_type[t] = by_type.get(t, 0) + 1
        for t, c in by_type.items():
            print(f"    {t}: {c}")

    open_invoices = [
        n for n, d in G.nodes(data=True)
        if d.get("node_type") == "journal_entry" and not d.get("is_cleared")
    ]
    print(f"  Open invoices (uncleared):  {len(open_invoices)}")


# ── Quick sample query ────────────────────────────────────────────────────────

def trace_order(G: nx.DiGraph, sales_order_id: str) -> None:
    """
    Walk the graph forward from a sales order and print what it touches.
    Useful for a quick end-to-end trace of one order.
    """
    if sales_order_id not in G:
        print(f"Order {sales_order_id} not found in graph.")
        return

    print(f"\nTrace: {sales_order_id}")
    visited = set()
    queue = [sales_order_id]

    while queue:
        node = queue.pop(0)
        if node in visited:
            continue
        visited.add(node)
        data = G.nodes[node]
        print(f"  [{data.get('node_type', '?')}] {node}")

        for _, neighbour, edge_data in G.out_edges(node, data=True):
            print(f"    --{edge_data['edge_type']}--> {neighbour}")
            queue.append(neighbour)


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    data_dir = sys.argv[1] if len(sys.argv) > 1 else "data"
    G = build_graph(data_dir)
    print_summary(G)

    # Trace one order end-to-end as a smoke test
    sales_orders = [n for n, d in G.nodes(data=True) if d.get("node_type") == "sales_order"]
    if sales_orders:
        trace_order(G, sales_orders[0])
