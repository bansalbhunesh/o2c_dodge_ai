from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Literal, Optional

from app.core.config import settings
from app.services.guardrails import DOMAIN_GUARDRAIL_MESSAGE, check_question, enforce_safe_sql
from app.models.graph import GraphResponse
from app.models.query import ChatEvidenceItem, ChatQueryResponse
from app.services.data_runtime import DataRuntime
from app.services.graph_service import trace_billing_subgraph
from app.services.llm_service import GeminiService, LLMUnavailableError
from queries import find_process_gaps


_BILLING_ID = re.compile(r"\b\d{8}\b")


@dataclass
class QueryPlan:
    action: Literal["sql", "graph_billing_trace", "graph_gaps", "guardrail", "fallback"]
    sql: str | None = None
    billing_document_id: str | None = None
    explanation: str = ""


def _schema_summary(runtime: DataRuntime) -> str:
    important_relations = [
        "flow_facts",
        "active_billing_documents",
        "sales_order_headers",
        "sales_order_items",
        "outbound_delivery_headers",
        "outbound_delivery_items",
        "billing_document_headers",
        "billing_document_items",
        "journal_entry_items_accounts_receivable",
        "payments_accounts_receivable",
        "products",
        "business_partners",
    ]
    lines: list[str] = []
    for relation in important_relations:
        cols = runtime.duckdb_conn.execute(f"describe {relation}").fetchall()
        col_text = ", ".join(f"{name}:{dtype}" for name, dtype, *_ in cols[:12])
        lines.append(f"- {relation}: {col_text}")
    return "\n".join(lines)


def _heuristic_plan(question: str) -> QueryPlan | None:
    text = question.lower()
    billing_doc_id = _BILLING_ID.search(question)

    decision = check_question(question)
    if not decision.allowed:
        return QueryPlan(action="guardrail", explanation=DOMAIN_GUARDRAIL_MESSAGE)

    if billing_doc_id and ("trace" in text or "flow" in text):
        return QueryPlan(
            action="graph_billing_trace",
            billing_document_id=billing_doc_id.group(0),
            explanation="Trace a billing document through the process graph.",
        )

    if "highest" in text and "billing" in text and ("product" in text or "products" in text):
        return QueryPlan(
            action="sql",
            sql=(
                "select product_id, count(distinct billing_document) as billing_document_count "
                "from flow_facts "
                "where billing_document is not null "
                "group by product_id "
                "order by billing_document_count desc, product_id "
                f"limit {settings.QUERY_RESULT_LIMIT}"
            ),
            explanation="Count distinct billing documents per product.",
        )

    if "broken" in text or "incomplete" in text or "delivered but not billed" in text:
        return QueryPlan(action="graph_gaps", explanation="Use graph gap detection for broken process flows.")

    if "billed without delivery" in text:
        return QueryPlan(
            action="sql",
            sql=(
                "select distinct bdi.billing_document, bdi.reference_sd_document as expected_delivery_document "
                "from billing_document_items bdi "
                "left join outbound_delivery_headers odh on bdi.reference_sd_document = odh.delivery_document "
                "where coalesce(bdi.reference_sd_document, '') <> '' "
                "and odh.delivery_document is null "
                f"limit {settings.QUERY_RESULT_LIMIT}"
            ),
            explanation="Look for billing items referencing missing deliveries.",
        )

    return None


async def _llm_plan(question: str, runtime: DataRuntime) -> QueryPlan | None:
    service = GeminiService()
    if not service.enabled:
        return None

    prompt = f"""
You are planning a dataset-grounded query for a SAP order-to-cash graph app.
Return strict JSON with keys: action, sql, billing_document_id, explanation.

Allowed actions:
- sql
- graph_billing_trace
- graph_gaps
- guardrail
- fallback

Rules:
- Reject unrelated/general-knowledge prompts with action=guardrail.
- Use graph_billing_trace for billing-document flow tracing questions.
- Use graph_gaps for broken/incomplete process-flow questions.
- Use sql for aggregate/tabular questions.
- SQL must be a single read-only SELECT or WITH...SELECT statement.
- Prefer these relations:
{_schema_summary(runtime)}

Question: {question}
""".strip()

    try:
        data = await service.generate_json(prompt)
    except LLMUnavailableError:
        return None

    action = data.get("action")
    if action not in {"sql", "graph_billing_trace", "graph_gaps", "guardrail", "fallback"}:
        return None

    return QueryPlan(
        action=action,
        sql=data.get("sql"),
        billing_document_id=data.get("billing_document_id"),
        explanation=data.get("explanation", ""),
    )


def _rows_to_highlights(rows: list[dict[str, Any]]) -> list[str]:
    candidate_fields = [
        "billing_document",
        "sales_order",
        "delivery_document",
        "journal_accounting_document",
        "payment_accounting_document",
        "customer_id",
        "product_id",
    ]
    highlights: list[str] = []
    for row in rows:
        for field in candidate_fields:
            value = row.get(field)
            if value not in (None, "", "nan") and str(value) not in highlights:
                highlights.append(str(value))
    return highlights[:20]


def _graph_response_for_highlights(runtime: DataRuntime, node_ids: list[str]) -> GraphResponse | None:
    if not node_ids:
        return None
    valid = [node_id for node_id in node_ids if node_id in runtime.graph]
    if not valid:
        return None
    return trace_billing_subgraph(runtime.graph, valid[0]) if len(valid) == 1 and runtime.graph.nodes[valid[0]].get("node_type") == "billing_doc" else None


def _summarize_sql_result(question: str, rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "No matching records were found in the dataset."

    preview = rows[:5]
    if "billing_document_count" in preview[0]:
        lines = [f"{row['product_id']}: {row['billing_document_count']} billing documents" for row in preview]
        return "Top products by associated billing documents:\n" + "\n".join(lines)

    if {"billing_document", "expected_delivery_document"} <= set(preview[0].keys()):
        lines = [f"{row['billing_document']} references missing delivery {row['expected_delivery_document']}" for row in preview]
        return "Billing items with missing delivery references:\n" + "\n".join(lines)

    return f"Found {len(rows)} matching row(s) for: {question}"


async def _llm_summarize(question: str, rows: list[dict[str, Any]]) -> str | None:
    service = GeminiService()
    if not service.enabled:
        return None

    prompt = (
        "Answer the user's question only using the provided result rows. "
        "If the rows are empty, say no matching data was found.\n\n"
        f"Question: {question}\n"
        f"Rows: {json.dumps(rows[:10], default=str)}"
    )
    try:
        return await service.generate_text(prompt)
    except LLMUnavailableError:
        return None


async def answer_question(question: str, runtime: DataRuntime) -> ChatQueryResponse:
    decision = check_question(question)
    if not decision.allowed:
        return ChatQueryResponse(answer=decision.message or DOMAIN_GUARDRAIL_MESSAGE, query_type="guardrail")

    plan = _heuristic_plan(question)
    if plan is None:
        plan = await _llm_plan(question, runtime) or QueryPlan(
            action="fallback",
            explanation="No deterministic or LLM plan was available.",
        )

    if plan.action == "guardrail":
        return ChatQueryResponse(answer=DOMAIN_GUARDRAIL_MESSAGE, query_type="guardrail")

    if plan.action == "graph_billing_trace":
        if not plan.billing_document_id:
            return ChatQueryResponse(
                answer="I could not identify a billing document ID to trace in the dataset.",
                query_type="fallback",
            )
        graph = trace_billing_subgraph(runtime.graph, plan.billing_document_id)
        payment_count = sum(1 for node in graph.nodes if node.type == "payment")
        journal_count = sum(1 for node in graph.nodes if node.type == "journal_entry")
        answer = (
            f"Traced billing document {plan.billing_document_id}. "
            f"The path includes {journal_count} journal entry node(s) and {payment_count} payment node(s)."
        )
        return ChatQueryResponse(
            answer=answer,
            query_type="graph",
            graph=graph,
            highlight_node_ids=[plan.billing_document_id],
        )

    if plan.action == "graph_gaps":
        report = find_process_gaps(runtime.graph)
        rows = [
            {
                "gap_type": gap.gap_type.value,
                "node_id": gap.node_id,
                "node_type": gap.node_type,
                "date": gap.date,
                "status_hint": gap.status_hint,
            }
            for gap in report.all_gaps()[: settings.QUERY_RESULT_LIMIT]
        ]
        answer = (
            f"Found {report.total} broken or incomplete flows: "
            f"{len(report.no_delivery)} sales orders with no delivery, "
            f"{len(report.no_billing)} deliveries with no billing, and "
            f"{len(report.no_journal)} billing documents with no journal entry."
        )
        return ChatQueryResponse(
            answer=answer,
            query_type="graph",
            evidence=[ChatEvidenceItem(title="Process gaps", rows=rows)],
            highlight_node_ids=[gap["node_id"] for gap in rows[:10]],
        )

    if plan.action == "sql" and plan.sql:
        safe_sql = enforce_safe_sql(plan.sql, set(runtime.table_names) | set(runtime.view_names))
        result = runtime.duckdb_conn.execute(safe_sql).fetchdf().head(settings.QUERY_RESULT_LIMIT)
        rows = result.to_dict(orient="records")
        answer = await _llm_summarize(question, rows) or _summarize_sql_result(question, rows)
        highlights = _rows_to_highlights(rows)
        return ChatQueryResponse(
            answer=answer,
            query_type="sql",
            sql=safe_sql,
            evidence=[ChatEvidenceItem(title="Query result", rows=rows[:10])],
            highlight_node_ids=highlights,
            graph=_graph_response_for_highlights(runtime, highlights),
        )

    return ChatQueryResponse(
        answer=(
            "I could not turn that into a safe dataset query yet. "
            "Try a billing-document trace, a product/billing ranking question, or a broken-flow question."
        ),
        query_type="fallback",
    )
