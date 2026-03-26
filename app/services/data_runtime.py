"""
Shared runtime for the SAP O2C dataset.

Builds:
- the NetworkX graph used for relationship traversal
- an in-memory DuckDB database with normalized entity tables/views
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import duckdb
import networkx as nx
import pandas as pd

from graph_builder import build_graph


def _to_snake(name: str) -> str:
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    name = re.sub(r"[^a-zA-Z0-9]+", "_", name)
    return name.strip("_").lower()


def _load_jsonl_entity(data_dir: Path, entity: str) -> pd.DataFrame:
    files = sorted((data_dir / entity).glob("*.jsonl"))
    if not files:
        raise FileNotFoundError(f"No JSONL files found in {data_dir / entity}")

    rows: list[dict] = []
    for file_path in files:
        with open(file_path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))

    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame

    frame.columns = [_to_snake(col) for col in frame.columns]
    object_cols = frame.select_dtypes(include=["object", "string"]).columns
    if len(object_cols) > 0:
        frame[object_cols] = frame[object_cols].apply(
            lambda series: series.map(lambda value: value.strip() if isinstance(value, str) else value)
        )
    return frame


def load_entity_frames(data_dir: str | Path) -> dict[str, pd.DataFrame]:
    data_dir = Path(data_dir)
    entity_frames: dict[str, pd.DataFrame] = {}

    for child in sorted(data_dir.iterdir()):
        if child.is_dir():
            entity_frames[child.name] = _load_jsonl_entity(data_dir, child.name)

    return entity_frames


def _create_table(connection: duckdb.DuckDBPyConnection, table_name: str, frame: pd.DataFrame) -> None:
    connection.register("_frame", frame)
    connection.execute(f"create or replace table {table_name} as select * from _frame")
    connection.unregister("_frame")


def _create_curated_views(connection: duckdb.DuckDBPyConnection) -> None:
    connection.execute(
        """
        create or replace view active_billing_documents as
        select *
        from billing_document_headers
        where coalesce(billing_document_is_cancelled, false) = false
        """
    )

    connection.execute(
        """
        create or replace view order_delivery_links as
        select distinct
            reference_sd_document as sales_order,
            delivery_document
        from outbound_delivery_items
        where coalesce(reference_sd_document, '') <> ''
        """
    )

    connection.execute(
        """
        create or replace view delivery_billing_links as
        select distinct
            reference_sd_document as delivery_document,
            billing_document
        from billing_document_items
        where coalesce(reference_sd_document, '') <> ''
        """
    )

    connection.execute(
        """
        create or replace view billing_journal_links as
        select distinct
            abd.billing_document,
            abd.company_code,
            abd.fiscal_year,
            abd.accounting_document,
            jear.accounting_document as journal_accounting_document,
            jear.customer,
            jear.posting_date,
            jear.amount_in_transaction_currency as journal_amount,
            jear.transaction_currency as journal_currency,
            jear.clearing_accounting_document,
            jear.clearing_date
        from active_billing_documents abd
        left join journal_entry_items_accounts_receivable jear
            on abd.accounting_document = jear.accounting_document
           and abd.company_code = jear.company_code
           and abd.fiscal_year = jear.fiscal_year
        """
    )

    connection.execute(
        """
        create or replace view journal_payment_links as
        select distinct
            jear.company_code,
            jear.fiscal_year,
            jear.accounting_document as journal_accounting_document,
            jear.clearing_accounting_document,
            pay.accounting_document as payment_accounting_document,
            pay.posting_date as payment_posting_date,
            pay.amount_in_transaction_currency as payment_amount,
            pay.transaction_currency as payment_currency
        from journal_entry_items_accounts_receivable jear
        left join payments_accounts_receivable pay
            on jear.clearing_accounting_document = pay.accounting_document
           and jear.company_code = pay.company_code
           and jear.fiscal_year = pay.fiscal_year
        """
    )

    connection.execute(
        """
        create or replace view flow_facts as
        select distinct
            soi.sales_order,
            soi.sales_order_item,
            soi.material as product_id,
            soi.net_amount as sales_order_item_net_amount,
            soh.sold_to_party as customer_id,
            od.delivery_document,
            dbl.billing_document,
            abd.billing_document_type,
            abd.billing_document_date,
            abd.total_net_amount as billing_total_net_amount,
            abd.transaction_currency as billing_currency,
            bjl.journal_accounting_document,
            bjl.posting_date as journal_posting_date,
            bjl.journal_amount,
            bjl.journal_currency,
            jpl.payment_accounting_document,
            jpl.payment_posting_date,
            jpl.payment_amount,
            jpl.payment_currency
        from sales_order_items soi
        left join sales_order_headers soh
            on soi.sales_order = soh.sales_order
        left join order_delivery_links od
            on soi.sales_order = od.sales_order
        left join delivery_billing_links dbl
            on od.delivery_document = dbl.delivery_document
        left join active_billing_documents abd
            on dbl.billing_document = abd.billing_document
        left join billing_journal_links bjl
            on abd.billing_document = bjl.billing_document
        left join journal_payment_links jpl
            on bjl.journal_accounting_document = jpl.journal_accounting_document
           and bjl.company_code = jpl.company_code
           and bjl.fiscal_year = jpl.fiscal_year
        """
    )


@dataclass
class DataRuntime:
    graph: nx.DiGraph
    duckdb_conn: duckdb.DuckDBPyConnection
    data_dir: Path
    table_names: list[str]
    view_names: list[str]


def build_data_runtime(data_dir: str | Path) -> DataRuntime:
    data_dir = Path(data_dir)
    graph = build_graph(data_dir)
    frames = load_entity_frames(data_dir)
    connection = duckdb.connect(database=":memory:")

    table_names: list[str] = []
    for entity_name, frame in frames.items():
        table_name = _to_snake(entity_name)
        _create_table(connection, table_name, frame)
        table_names.append(table_name)

    _create_curated_views(connection)

    return DataRuntime(
        graph=graph,
        duckdb_conn=connection,
        data_dir=data_dir,
        table_names=sorted(table_names),
        view_names=[
            "active_billing_documents",
            "order_delivery_links",
            "delivery_billing_links",
            "billing_journal_links",
            "journal_payment_links",
            "flow_facts",
        ],
    )
