let cy;
let selectedNodeId = null;

function addMessage(role, text, metaText = "") {
  const container = document.getElementById("chat-messages");
  const message = document.createElement("div");
  message.className = `message ${role}`;
  message.textContent = text;
  if (metaText) {
    const meta = document.createElement("small");
    meta.textContent = metaText;
    message.appendChild(meta);
  }
  container.appendChild(message);
  container.scrollTop = container.scrollHeight;
}

function graphElementsFromResponse(data) {
  const nodes = data.nodes.map((node) => ({
    data: {
      id: node.id,
      label: `${node.type}: ${node.label}`,
      rawLabel: node.label,
      type: node.type,
      properties: node.properties,
    },
  }));

  const edges = data.edges.map((edge) => ({
    data: {
      id: edge.id,
      source: edge.source,
      target: edge.target,
      label: edge.relationship,
      properties: edge.properties,
    },
  }));

  return [...nodes, ...edges];
}

async function fetchJson(url, options = {}) {
  const response = await fetch(url, options);
  if (!response.ok) {
    throw new Error(await response.text());
  }
  return response.json();
}

function setDetail(detail) {
  document.getElementById("node-detail").textContent = JSON.stringify(detail, null, 2);
}

function mergeGraph(data, shouldFit = true) {
  const elements = graphElementsFromResponse(data);
  cy.batch(() => {
    elements.forEach((el) => {
      const existing = cy.getElementById(el.data.id);
      if (existing.length === 0) {
        cy.add(el);
      }
    });
  });
  cy.layout({ name: "cose", animate: false }).run();
  if (shouldFit) {
    cy.fit(undefined, 40);
  }
}

function highlightNodes(nodeIds = []) {
  cy.nodes().removeClass("highlighted");
  nodeIds.forEach((id) => {
    cy.getElementById(id).addClass("highlighted");
  });
}

async function loadOverview() {
  const data = await fetchJson("/api/v1/graph?limit=120");
  cy.elements().remove();
  cy.add(graphElementsFromResponse(data));
  cy.layout({ name: "cose", animate: false }).run();
  cy.fit(undefined, 40);
}

async function loadRuntimeInfo() {
  const data = await fetchJson("/api/v1/graph/runtime");
  document.getElementById("runtime-status").textContent =
    `${data.graph_nodes} nodes | ${data.graph_edges} edges | ${data.tables.length} tables`;
}

async function onSearch() {
  const query = document.getElementById("search-input").value.trim();
  const nodeType = document.getElementById("node-type-filter").value;
  if (!query) {
    await loadOverview();
    return;
  }
  const params = new URLSearchParams({ q: query, limit: "30" });
  if (nodeType) {
    params.set("node_type", nodeType);
  }
  const results = await fetchJson(`/api/v1/graph/search?${params.toString()}`);
  const nodeIds = results.items.map((item) => item.id);
  const response = await fetchJson(`/api/v1/graph?limit=1`);
  response.nodes = results.items;
  response.edges = [];
  cy.elements().remove();
  cy.add(graphElementsFromResponse(response));
  cy.layout({ name: "grid", animate: false }).run();
  highlightNodes(nodeIds);
}

async function onExpandSelected() {
  if (!selectedNodeId) {
    return;
  }
  const data = await fetchJson(`/api/v1/graph/neighbours/${encodeURIComponent(selectedNodeId)}?depth=2&limit=120`);
  mergeGraph(data, false);
  highlightNodes([selectedNodeId]);
}

async function onAsk() {
  const input = document.getElementById("chat-input");
  const question = input.value.trim();
  if (!question) {
    return;
  }

  addMessage("user", question);
  input.value = "";

  try {
    const response = await fetchJson("/api/v1/query/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    });
    addMessage("assistant", response.answer, response.query_type || "");
    if (response.graph) {
      mergeGraph(response.graph, false);
    }
    if (response.highlight_node_ids) {
      highlightNodes(response.highlight_node_ids);
    }
  } catch (error) {
    addMessage("assistant", `Request failed: ${error.message}`);
  }
}

function setupCytoscape() {
  cy = cytoscape({
    container: document.getElementById("graph"),
    elements: [],
    style: [
      {
        selector: "node",
        style: {
          "background-color": "#2563eb",
          label: "data(label)",
          color: "#e2e8f0",
          "font-size": 10,
          "text-wrap": "wrap",
          "text-max-width": 80,
          "text-valign": "center",
          "text-halign": "center",
          width: 34,
          height: 34,
        },
      },
      {
        selector: 'node[type = "customer"]',
        style: { "background-color": "#0ea5e9" },
      },
      {
        selector: 'node[type = "product"]',
        style: { "background-color": "#10b981" },
      },
      {
        selector: 'node[type = "billing_doc"]',
        style: { "background-color": "#f59e0b" },
      },
      {
        selector: 'node[type = "journal_entry"], node[type = "payment"]',
        style: { "background-color": "#8b5cf6" },
      },
      {
        selector: "edge",
        style: {
          width: 2,
          "line-color": "#64748b",
          "target-arrow-color": "#64748b",
          "target-arrow-shape": "triangle",
          "curve-style": "bezier",
          label: "data(label)",
          "font-size": 9,
          color: "#94a3b8",
        },
      },
      {
        selector: ".highlighted",
        style: {
          "border-width": 4,
          "border-color": "#f8fafc",
        },
      },
    ],
    layout: { name: "cose", animate: false },
  });

  cy.on("tap", "node", async (event) => {
    selectedNodeId = event.target.id();
    const detail = await fetchJson(`/api/v1/graph/node/${encodeURIComponent(selectedNodeId)}`);
    document.getElementById("selection-hint").textContent = `${detail.node.type}: ${detail.node.label}`;
    setDetail(detail);
    highlightNodes([selectedNodeId]);
  });
}

async function init() {
  setupCytoscape();
  await Promise.all([loadRuntimeInfo(), loadOverview()]);

  document.getElementById("search-btn").addEventListener("click", onSearch);
  document.getElementById("reset-btn").addEventListener("click", loadOverview);
  document.getElementById("expand-btn").addEventListener("click", onExpandSelected);
  document.getElementById("ask-btn").addEventListener("click", onAsk);

  addMessage(
    "assistant",
    "Ask about billing flows, top products, broken order-to-cash paths, or open invoices."
  );
}

init().catch((error) => {
  document.getElementById("runtime-status").textContent = `Init failed: ${error.message}`;
});
