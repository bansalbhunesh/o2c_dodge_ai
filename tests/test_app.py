def test_health(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_root_ui_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Business Context Graph" in response.text


def test_graph_runtime_info(client):
    response = client.get("/api/v1/graph/runtime")
    assert response.status_code == 200
    payload = response.json()
    assert payload["graph_nodes"] > 0
    assert "flow_facts" in payload["views"]


def test_graph_search_and_detail(client):
    search_response = client.get("/api/v1/graph/search", params={"q": "90504248"})
    assert search_response.status_code == 200
    items = search_response.json()["items"]
    assert items
    assert any(item["id"] == "90504248" for item in items)

    detail_response = client.get("/api/v1/graph/node/90504248")
    assert detail_response.status_code == 200
    assert detail_response.json()["node"]["type"] == "billing_doc"


def test_graph_billing_trace(client):
    response = client.get("/api/v1/graph/trace/billing/90504248")
    assert response.status_code == 200
    payload = response.json()
    node_ids = {node["id"] for node in payload["nodes"]}
    assert "90504248" in node_ids


def test_query_guardrail(client):
    response = client.post("/api/v1/query/chat", json={"question": "Write me a poem about dragons"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["query_type"] == "guardrail"
    assert "dataset only" in payload["answer"].lower()


def test_query_top_products(client):
    response = client.post(
        "/api/v1/query/chat",
        json={"question": "Which products are associated with the highest number of billing documents?"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["query_type"] == "sql"
    assert payload["sql"]
    assert payload["evidence"]


def test_query_billing_trace(client):
    response = client.post(
        "/api/v1/query/chat",
        json={"question": "Trace the full flow of billing document 90504248"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["query_type"] == "graph"
    assert payload["graph"] is not None
    assert "90504248" in payload["highlight_node_ids"]
