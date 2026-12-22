# REST API Reference

Base URL: `http://localhost:8000`  
Interactive Swagger UI: `http://localhost:8000/docs`  
OpenAPI JSON: `http://localhost:8000/openapi.json`

## System

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/` | Service metadata and docs link |
| `GET` | `/health` | Backend, Neo4j, and ChromaDB health plus safe (secret-free) config summary |
| `GET` | `/api/v1/agents` | Lists the 5 CrewAI agents with roles, goals, and Pydantic input/output schema names |

## Workflow Runs

| Method | Endpoint | Description |
| --- | --- | --- |
| `POST` | `/api/v1/runs` | Queue a new feature request (`202 Accepted`), returns `run_id` |
| `GET` | `/api/v1/runs` | List all runs (newest first) |
| `GET` | `/api/v1/runs/{run_id}` | Full run status, per-agent timeline, QA report, graph commits, and evaluation metrics |
| `GET` | `/api/v1/runs/{run_id}/events` | Structured JSONL event audit log |
| `GET` | `/api/v1/runs/{run_id}/stream` | Server-Sent Events (SSE) live stream of run events |
| `GET` | `/api/v1/runs/{run_id}/artifacts` | List generated workspace files and contents |
| `GET` | `/api/v1/runs/{run_id}/download` | Download generated project workspace + metadata as a `.zip` archive |

### Submit a Feature Request

```bash
curl -X POST http://localhost:8000/api/v1/runs \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "Build an e-commerce checkout system that accepts card and UPI payments, deducts inventory, and emails an invoice.",
    "project_name": "ecommerce-checkout",
    "target_language": "python",
    "target_framework": "fastapi",
    "max_retries": 3
  }'
```

Response (`202 Accepted`):

```json
{
  "run_id": "run-a1b2c3d4e5",
  "status": "pending",
  "message": "Run queued successfully. Poll /runs/{run_id} or subscribe to /runs/{run_id}/stream."
}
```

### SSE Stream Event Format

`GET /api/v1/runs/{run_id}/stream` emits `text/event-stream` lines:

```text
data: {"timestamp":"...","event":"step_started","agent":"requirements","iteration":1}

data: {"timestamp":"...","event":"qa_failed","iteration":1,"failed_count":1,"failures":[...]}

data: {"timestamp":"...","event":"qa_passed","iteration":2,"coverage_pct":93.0}

data: {"timestamp":"...","event":"run_finished","status":"completed","passed":true,"metrics":{...}}
```

## Knowledge Graph & Impact Analysis

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/v1/graph/schema` | Allowed node labels, relationship types, and canonical patterns |
| `GET` | `/api/v1/graph/stats` | Node and relationship counts grouped by label/type |
| `GET` | `/api/v1/graph/subgraph?run_id=...&limit=250` | Graph slice for visualization (optional `run_id` filter) |
| `GET` | `/api/v1/graph/traceability?run_id=...` | End-to-end Requirement → Service → Endpoint → Function → Passing Test table |
| `GET` | `/api/v1/graph/coverage?run_id=...` | Requirement-to-passing-TestCase coverage percentage |
| `GET` | `/api/v1/graph/reusable-functions?keywords=payment,upi` | Existing `Function` nodes for utility reuse |
| `POST` | `/api/v1/graph/context` | Keyword lookup returning matching subgraph + non-Library neighbors |
| `GET` | `/api/v1/graph/impact/{node_id}?max_depth=6` | Downstream impact analysis and ordered regeneration plan (`404` if missing) |

### Impact Analysis Example

```bash
curl http://localhost:8000/api/v1/graph/impact/REQ-CHECKOUT-001?max_depth=6
```

Returns impacted `user_stories`, `services`, `endpoints`, `database_models`, `functions`, `files`, `test_cases`, `documents`, `total_impacted`, and an ordered `regeneration_plan`.

## RAG Vector Store (ChromaDB)

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/v1/rag/stats` | Chunk counts across `requirements`, `code`, and `docs` collections |
| `POST` | `/api/v1/rag/search` | Semantic search across one collection or `all` |
| `POST` | `/api/v1/rag/index` | Index a text/code document directly into ChromaDB |

```bash
curl -X POST http://localhost:8000/api/v1/rag/search \
  -H "Content-Type: application/json" \
  -d '{"query": "UPI payment authorization and invoice", "collection": "all", "top_k": 5}'
```
