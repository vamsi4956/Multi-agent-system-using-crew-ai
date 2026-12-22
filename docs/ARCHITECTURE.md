# System Architecture

## High-Level Overview

```mermaid
flowchart LR
    User["User / React Dashboard"] --> API["FastAPI Backend + RunManager"]
    API --> Crew["CrewAI Orchestrator"]
    Crew --> Req["1. Requirements Agent"]
    Req --> Arch["2. Architect Agent"]
    Arch --> Dev["3. Developer Agent"]
    Dev --> QA["4. QA Agent"]
    QA --> Sandbox["Isolated Docker Sandbox (pytest + cov)"]
    Sandbox -- "FAIL (structured errors, up to N retries)" --> Dev
    Sandbox -- "PASS (commit VERIFIES edges)" --> DevOps["5. DevOps & Docs Agent"]
    DevOps --> Zip["Artifacts + ZIP Download"]

    Req <--> KG[("Neo4j 5 Knowledge Graph")]
    Arch <--> KG
    Dev <--> KG
    QA <--> KG
    DevOps <--> KG

    Req <--> RAG[("ChromaDB Vector Store")]
    Arch <--> RAG
    Dev <--> RAG
    QA <--> RAG
    DevOps <--> RAG
```

## Shared Knowledge Graph Schema (Neo4j 5)

**Node Labels (10)**:
`Requirement`, `UserStory`, `Service`, `APIEndpoint`, `DatabaseModel`, `Function`, `File`, `Library`, `TestCase`, `Document`

**Relationship Types (8)**:
`IMPLEMENTED_BY`, `EXPOSES`, `DEPENDS_ON`, `CALLS`, `IMPORTS`, `VERIFIES`, `DERIVED_FROM`, `DOCUMENTED_BY`

**Canonical Traceability Chain**:

```text
UserStory -[:DERIVED_FROM]-> Requirement
Requirement -[:IMPLEMENTED_BY]-> Service
Service -[:EXPOSES]-> APIEndpoint
Service -[:DEPENDS_ON]-> DatabaseModel
APIEndpoint -[:IMPLEMENTED_BY]-> Function
Function -[:CALLS]-> Function
Function -[:IMPLEMENTED_BY]-> File
File -[:IMPORTS]-> Library
TestCase -[:VERIFIES]-> Requirement
Requirement -[:DOCUMENTED_BY]-> Document
```

### Safety & Query Accuracy Guarantees
- **Cypher injection prevention**: every node label and relationship type is validated against strict `NodeLabel` / `RelationshipType` allowlists; all values are passed as Neo4j query parameters.
- **Noise-free impact analysis**: traversal clamps hop depth (`1..10`) and skips bridging through `Library`, `Requirement`, and `Document` nodes so shared frameworks (e.g., `fastapi`) do not cause unrelated false positives.
- **Property sanitization**: nested dicts/lists are JSON-encoded and `id` overrides are blocked.

## RAG Layer (ChromaDB)

Three namespaced collections (`<prefix>_requirements`, `<prefix>_code`, `<prefix>_docs`):
- **Prose / Markdown**: paragraph-aware overlapping chunking.
- **Python source**: AST-based splitting along top-level `class` / `def` boundaries (line fallback on syntax errors).
- **Deterministic SHA-256 IDs**: idempotent upserts prevent duplicate vectors on re-indexing.
- **Embeddings**: configurable via `EMBEDDING_PROVIDER` (`default` local ONNX `all-MiniLM-L6-v2` or `ollama`).

## Docker Sandbox Isolation

Generated code is **never** executed on the host. `DockerSandboxRunner` runs `pytest` inside a disposable non-root container with:
- `network_disabled=true`
- `mem_limit=512m` (configurable)
- `nano_cpus` CPU cap
- `pids_limit=128`
- `cap_drop=["ALL"]`
- `security_opt=["no-new-privileges"]`
- Strict timeout kill + forced container removal
- Path traversal blocking (`safe_resolve_relative_path`)

## Evaluation Metrics

Implemented in `backend/app/evaluation.py` and `backend/tests/evaluate.py`:
1. **Test Pass Rate**: percentage of executed pytest tests passing.
2. **Feedback Iterations to Pass**: number of Developer↔QA cycles required to pass.
3. **Requirement-to-Test Traceability Coverage**: percentage of `Requirement` nodes with at least one passing `TestCase-[:VERIFIES]->Requirement` edge.
4. **Time per Run**: wall-clock duration per run (avg/min/max).
