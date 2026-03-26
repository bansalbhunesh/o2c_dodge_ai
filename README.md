# Graph-Based Data Modeling and Query System

Single-app FastAPI implementation for the SAP order-to-cash assignment. The app:

- builds a context graph from the SAP dataset
- exposes graph exploration APIs
- loads the same dataset into DuckDB for analytics queries
- serves a lightweight built-in UI with a graph canvas and chat panel
- supports guarded natural-language querying with heuristic fallback and optional Gemini planning/answering

## Architecture

```mermaid
flowchart LR
    browser[BrowserUI]
    api[FastAPIApp]
    runtime[SharedDataRuntime]
    graphStore[NetworkXGraph]
    sqlStore[DuckDB]
    llm[GeminiAPI]

    browser --> api
    api --> runtime
    runtime --> graphStore
    runtime --> sqlStore
    api --> llm
```

## Key Design Decisions

### Graph model

The primary graph builder is [`graph_builder.py`](graph_builder.py). It models:

- nodes: `customer`, `product`, `sales_order`, `delivery`, `billing_doc`, `journal_entry`, `payment`
- edges: `PLACED`, `CONTAINS`, `FULFILLED_BY`, `BILLED_AS`, `POSTED_TO`, `CLEARED_BY`

This gives a clean process graph that can answer traceability questions like:

- billing document -> journal entry -> payment
- sales order -> delivery -> billing
- broken flow detection through missing expected edges

### Database / storage choice

The app uses two representations of the same dataset at startup:

- `NetworkX` for relationship traversal and graph visualization
- `DuckDB` for fast analytical questions over normalized entity tables and curated views such as `flow_facts`

This hybrid design keeps graph traversal intuitive while making aggregate questions much easier to express and execute safely.

### LLM prompting strategy

The NL interface uses a hybrid planner:

- deterministic heuristics for common assignment questions
- optional Gemini planning/summarization when `GEMINI_API_KEY` is configured

When Gemini is enabled, the model is prompted to return strict JSON with a constrained action type:

- `sql`
- `graph_billing_trace`
- `graph_gaps`
- `guardrail`
- `fallback`

For SQL plans, the app only accepts read-only `SELECT` / `WITH ... SELECT` queries and validates referenced relations against a whitelist of loaded tables/views.

### Guardrails

Guardrails are enforced in [`app/services/guardrails.py`](app/services/guardrails.py):

- unrelated prompts are rejected with a domain-only response
- SQL is limited to read-only statements
- dangerous SQL keywords are blocked
- referenced relations must belong to the known dataset runtime

## Project Structure

```text
app/
  core/
    config.py
    graph_state.py
    logging_config.py
  middleware/
    request_id.py
  models/
    graph.py
    invoices.py
    invoice_summary.py
    billing.py
    gaps.py
    query.py
  routes/
    ui.py
    graph.py
    query.py
    invoices.py
    billing.py
    gaps.py
    health.py
  services/
    data_runtime.py
    graph_service.py
    query_service.py
    guardrails.py
    llm_service.py
    invoice_service.py
  static/
    index.html
    styles.css
    app.js
graph_builder.py
queries.py
tests/
```

## Setup

### 1. Install dependencies

```bash
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

### 2. Extract the dataset

Expected location:

```text
data/sap-o2c-data/
```

If your dataset lives elsewhere, set `O2C_DATA_DIR` in `.env`.

The extracted dataset is intentionally excluded from git via `.gitignore`. The repository contains the application code, not the raw submission dataset.

### 3. Configure environment

Copy `.env.example` to `.env`.

Gemini is optional. Without an API key the app still works using deterministic routing/fallbacks.

```env
PROJECT_NAME=Business Graph API
VERSION=0.1.0
O2C_DATA_DIR=data/sap-o2c-data
O2C_DATA_URL=
INVOICE_CACHE_TTL_SECONDS=60
GEMINI_API_KEY=
GEMINI_MODEL=gemini-1.5-flash
QUERY_RESULT_LIMIT=50
```

### 4. Run the app

```bash
python -m uvicorn app.main:app --reload
```

Open:

- UI: [http://localhost:8000/](http://localhost:8000/)
- Swagger: [http://localhost:8000/docs](http://localhost:8000/docs)

## Deployment

The app is deployment-friendly because it is a single FastAPI service with a static built-in frontend.

Typical deployment targets:

- Render
- Railway
- Fly.io
- any VM/container running `uvicorn`

Minimal start command:

```bash
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Deployment requirements:

- set `O2C_DATA_DIR` to the mounted dataset location
- or set `O2C_DATA_URL` to a direct downloadable ZIP URL containing `sap-o2c-data/`
- optionally set `GEMINI_API_KEY` for LLM-backed planning/summarization
- ensure the dataset directory is present at runtime

### Vercel

The repo includes:

- [`api/index.py`](api/index.py) as the Vercel Python entrypoint
- [`vercel.json`](vercel.json) routing all requests through FastAPI

Recommended Vercel env vars:

- `O2C_DATA_URL`: required unless you vendor the dataset another way
- `GEMINI_API_KEY`: optional
- `GEMINI_MODEL`: optional, defaults to `gemini-1.5-flash`
- `QUERY_RESULT_LIMIT`: optional

If you use the provided Google Drive dataset link, use a direct-download form, not the `/view` page. The app also supports Google Drive file links and converts them internally when possible.

## Main API Surface

### Graph exploration

- `GET /api/v1/graph`
- `GET /api/v1/graph/runtime`
- `GET /api/v1/graph/stats`
- `GET /api/v1/graph/search?q=...`
- `GET /api/v1/graph/node/{node_id}`
- `GET /api/v1/graph/neighbours/{node_id}?depth=2`
- `GET /api/v1/graph/trace/billing/{billing_doc_id}`

### Query interface

- `POST /api/v1/query/chat`

Example body:

```json
{
  "question": "Which products are associated with the highest number of billing documents?"
}
```

### Existing business APIs

- `GET /api/v1/invoices/open`
- `GET /api/v1/invoices/open/export?format=csv`
- `GET /api/v1/invoices/summary`
- `POST /api/v1/invoices/cache/clear`
- `GET /api/v1/billing/{billing_doc_id}`
- `GET /api/v1/gaps/`

## Example Questions

The current app is designed to answer questions such as:

- Which products are associated with the highest number of billing documents?
- Trace the full flow of billing document `90504248`
- Identify sales orders that have broken or incomplete flows

Current deterministic coverage is strongest for:

- top/bottom style analytics over products and billing flows
- billing-document trace questions
- broken or incomplete process-flow questions

If Gemini is configured, the app can route a broader set of in-domain questions while still enforcing SQL/domain guardrails.

## Testing

```bash
python -m pytest -q
```

The test suite covers:

- health and UI serving
- graph runtime/search/detail/trace endpoints
- guarded NL query behavior
- SQL-backed and graph-backed chat responses

## Submission Notes

### Demo link

Run locally or deploy the FastAPI app to any public host. The implementation is self-contained and does not require auth.

### Public GitHub repository

Publish this folder as a public repository.

### AI coding session logs

Place exported Cursor / Claude / other transcripts under:

```text
submission_artifacts/ai_session_logs/
```

You can zip that folder for submission.
