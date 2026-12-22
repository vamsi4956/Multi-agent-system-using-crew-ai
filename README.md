# Multi-Agent AI Software Engineering Assistant (CrewAI + Knowledge Graph)

An end-to-end multi-agent software engineering platform orchestrated with **CrewAI**, powered by a **Neo4j 5 Knowledge Graph** (shared semantic memory), **ChromaDB** (RAG vector store), an **isolated Docker sandbox** for executing generated code, a **FastAPI** backend with live SSE streaming, and a **React + Vite + Tailwind** dashboard.

## Capabilities

- **5 Specialized CrewAI Agents** with strict Pydantic v2 input/output schemas and role-scoped tools:
  1. **Requirements Agent** — extracts requirements, Agile user stories, acceptance criteria, and Gherkin scenarios
  2. **Architect Agent** — designs OpenAPI YAML/JSON contracts, database schemas, function signatures, and Neo4j graph specs
  3. **Developer Agent** — queries Neo4j for reusable functions first, writes complete runnable code, and fixes QA failures
  4. **QA Agent** — writes traceable pytest suites, runs them in an isolated Docker sandbox, and emits `TestCase-[:VERIFIES]->Requirement` edges on pass
  5. **DevOps & Docs Agent** — generates `README.md`, `docs/API.md`, `docs/swagger.html`, `Dockerfile`, `docker-compose.yml`, and GitHub Actions CI/CD
- **Traceability & Impact Analysis** — links `Requirement → Service → APIEndpoint → Function → TestCase` in Neo4j and computes ordered regeneration plans when a requirement changes.
- **Closed QA-to-Developer Feedback Loop** — automatically sends structured test failures back to the Developer Agent up to `MAX_QA_RETRIES`.
- **Interactive Web Dashboard** — feature request form, live SSE agent progress, code viewer, ZIP download, test/traceability report, draggable SVG Knowledge Graph with one-click impact highlighting, and RAG search.
- **Evaluation Harness** — tracks test pass rate, feedback iterations to pass, requirement-to-test traceability coverage, and time per run.

## Architecture & Documentation

- [System Architecture](docs/ARCHITECTURE.md)
- [REST API Reference](docs/API.md)
- [End-to-End Demo Walkthrough (E-Commerce Checkout)](docs/DEMO_WALKTHROUGH.md)

## Repository Structure

```text
multi agent system using crew ai/
├── .github/workflows/ci.yml   # GitHub Actions CI/CD pipeline
├── backend/
│   ├── app/                   # Config, structured logging, FastAPI entrypoint, evaluation
│   ├── agents/                # Five CrewAI agents, LLM factory, tools, Pydantic schemas
│   ├── crew/                  # Orchestrator, feedback loop, task builders, artifact store
│   ├── graph/                 # Neo4j 5 schema, safe parameterized Cypher service, demo seed
│   ├── rag/                   # ChromaDB chunking, embeddings, RAG service, demo seed
│   ├── sandbox/               # Hardened Docker sandbox runner + Dockerfile.sandbox
│   ├── api/                   # FastAPI REST endpoints + SSE run manager
│   ├── tests/                 # Platform tests (Phases 0–7) + evaluate.py CLI
│   ├── Dockerfile
│   ├── pyproject.toml
│   └── requirements.txt
├── frontend/                  # React + Vite + Tailwind dashboard + interactive SVG graph
├── docs/                      # ARCHITECTURE.md, API.md, DEMO_WALKTHROUGH.md
├── runs/                      # Per-run artifacts, logs, ZIP archives, evaluation reports
├── docker-compose.yml
├── .env.example
└── README.md
```

## Quick Start

```powershell
cd "C:\Users\vamsi\Downloads\multi agent system using crew ai"
Copy-Item .env.example .env
# Edit .env to set NEO4J_PASSWORD and your LLM provider credentials (Gemini / Groq / Ollama)

docker compose up -d --build
```

Default URLs:
- **Dashboard**: `http://localhost:5173`
- **FastAPI Backend & Swagger**: `http://localhost:8000` / `http://localhost:8000/docs`
- **Neo4j Browser**: `http://localhost:7474` (Bolt: `bolt://localhost:7687`)
- **ChromaDB**: `http://localhost:8001`

## Verification & Evaluation Commands

```powershell
# Initialize & seed sample checkout Knowledge Graph
docker compose exec backend python -m graph.seed_demo

# Seed & test ChromaDB RAG layer
docker compose exec backend python -m rag.seed_demo

# Run full platform test suite (Phases 0–7)
docker compose exec backend pytest

# Run evaluation benchmark (exports JSON + Markdown report to runs/)
docker compose exec backend python -m tests.evaluate --mode simulated

# Build offline isolated sandbox image
docker build -t mas-sandbox:py311 -f backend/sandbox/Dockerfile.sandbox backend/sandbox
```

## Build Phases

- [x] **Phase 0**: Project setup, Docker Compose (Neo4j, ChromaDB, backend), config, structured logging
- [x] **Phase 1**: Knowledge graph layer + schema + queries
- [x] **Phase 2**: RAG layer (indexing and retrieval)
- [x] **Phase 3**: Five agents with tools and Pydantic schemas
- [x] **Phase 4**: Crew orchestration with QA-to-Developer feedback loop + Docker sandbox
- [x] **Phase 5**: FastAPI backend and run tracking
- [x] **Phase 6**: React dashboard with interactive graph visualization
- [x] **Phase 7**: Platform tests and evaluation script
- [x] **Phase 8**: Documentation, CI/CD, and final demo walkthrough
