# End-to-End Demo Walkthrough: E-Commerce Checkout System

Target prompt:
> **"Build an e-commerce checkout system that accepts card and UPI payments, deducts inventory, and emails an invoice."**

## 1. Configure Environment

```powershell
cd "C:\Users\vamsi\Downloads\multi agent system using crew ai"
Copy-Item .env.example .env
```

Edit `.env`:
- Set `NEO4J_PASSWORD=your_secure_password`
- Choose **one** LLM provider:
  - **Google Gemini**: `LLM_PROVIDER=gemini`, `GEMINI_API_KEY=...`
  - **Groq**: `LLM_PROVIDER=groq`, `GROQ_API_KEY=gsk_...`
  - **Local Ollama**: `LLM_PROVIDER=ollama`, `LLM_MODEL=llama3.1:8b`, `OLLAMA_BASE_URL=http://ollama:11434`

*(Optional for live sandbox execution inside Docker Compose)*:
1. Build the offline sandbox image:
   ```powershell
   docker build -t mas-sandbox:py311 -f backend/sandbox/Dockerfile.sandbox backend/sandbox
   ```
2. Set `SANDBOX_DOCKER_IMAGE=mas-sandbox:py311` in `.env`.
3. Uncomment `- /var/run/docker.sock:/var/run/docker.sock` under `backend.volumes` in `docker-compose.yml`.

## 2. Start the Full Stack

```powershell
docker compose up -d --build
docker compose ps
```

*(If using local Ollama inside Docker: `docker compose --profile ollama up -d` and pull a model via `docker compose exec ollama ollama pull llama3.1:8b`.)*

Service URLs:
- **Web Dashboard**: `http://localhost:5173`
- **FastAPI Docs (Swagger)**: `http://localhost:8000/docs`
- **Neo4j Browser**: `http://localhost:7474`
- **ChromaDB**: `http://localhost:8001`

## 3. Verify Platform Health

```powershell
Invoke-RestMethod http://localhost:8000/health | ConvertTo-Json -Depth 5
```

Confirm `"status": "ok"` with both `neo4j` and `chromadb` online.

## 4. Run the Checkout Demo from the Dashboard

1. Open `http://localhost:5173`.
2. In **New Feature Request**, click **Load Checkout Demo** (or type the prompt manually) and click **Run Multi-Agent Pipeline**.
3. Watch the **Agent Pipeline** tab update live via SSE:
   - **Requirements Agent** creates `REQ-*` & `US-*` nodes with acceptance criteria and Gherkin scenarios.
   - **Architect Agent** emits OpenAPI YAML/JSON, DB schema, function signatures, and `Service`/`APIEndpoint`/`DatabaseModel` graph nodes.
   - **Developer Agent** checks `graph_reusable_functions` first and writes complete runnable source code.
   - **QA Agent** authors pytest suites and executes them inside the isolated Docker sandbox. If any test fails, the structured failure report loops back to the Developer Agent (up to `MAX_QA_RETRIES`).
   - On **PASS**, `TestCase-[:VERIFIES]->Requirement` edges are committed to Neo4j.
   - **DevOps & Docs Agent** generates `README.md`, `docs/API.md`, `docs/swagger.html`, `Dockerfile`, `docker-compose.yml`, and `.github/workflows/ci.yml`.
4. Switch to **Generated Files** to inspect code and click **Download ZIP** to export the runnable project.
5. Switch to **Tests & Traceability** to verify the pytest report, coverage bar, and requirement-to-test matrix.

## 5. Demo Impact Analysis in the Knowledge Graph

1. Open the **Knowledge Graph** tab (or seed sample data quickly with `docker compose exec backend python -m graph.seed_demo`).
2. Click any `Requirement` node (e.g., `REQ-CHECKOUT-001`).
3. Click **Run Impact Analysis**.
4. Observe every affected `UserStory`, `Service`, `APIEndpoint`, `DatabaseModel`, `Function`, `File`, `TestCase`, and `Document` highlighted in amber alongside the ordered **regeneration plan**.

## 6. Run Tests & Generate Evaluation Report

```powershell
# All platform tests (Phases 0-7)
docker compose exec backend pytest

# Simulated 3-scenario evaluation benchmark
docker compose exec backend python -m tests.evaluate --mode simulated

# Evaluate your live runs saved in runs/
docker compose exec backend python -m tests.evaluate --mode stored
```

Reports are written to `runs/evaluation_report.json` and `runs/evaluation_report.md`.
