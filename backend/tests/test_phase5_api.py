"""API integration tests for Phase 5 FastAPI endpoints (using offline fakes)."""

from __future__ import annotations

import io
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from agents.schemas import (
    ArchitectOutput,
    DeveloperOutput,
    DevOpsDocsOutput,
    GeneratedFile,
    QAOutput,
    QAReport,
    RequirementNodeSpec,
    RequirementsOutput,
)
from api.run_manager import RunManager
from app.config import Settings
from app.main import create_app
from crew.artifacts import RunArtifactStore
from crew.orchestrator import SoftwareEngineeringOrchestrator
from graph.schema import (
    GraphNode,
    GraphStats,
    ImpactAnalysisResult,
    NodeLabel,
    Subgraph,
    TraceabilityRow,
)
from graph.service import KnowledgeGraphError
from rag.service import RetrievedChunk
from sandbox.runner import DockerSandboxRunner, SandboxResult


class _FakeKG:
    def health_check(self) -> dict[str, Any]:
        return {"status": "ok", "uri": "bolt://fake:7687"}

    def get_stats(self) -> GraphStats:
        return GraphStats(node_counts={"Requirement": 1}, relationship_counts={}, total_nodes=1, total_relationships=0)

    def get_subgraph(self, run_id: str | None = None, limit: int = 250) -> Subgraph:
        return Subgraph(
            nodes=[GraphNode(id="REQ-1", label=NodeLabel.REQUIREMENT, properties={"title": "Checkout"})]
        )

    def get_traceability_matrix(self, run_id: str | None = None) -> list[TraceabilityRow]:
        return [TraceabilityRow(requirement_id="REQ-1", requirement_title="Checkout", is_verified=True)]

    def get_traceability_coverage(self, run_id: str | None = None) -> dict[str, Any]:
        return {"total_requirements": 1, "verified_requirements": 1, "coverage_pct": 100.0, "unverified_ids": []}

    def find_reusable_functions(self, keywords=None, limit: int = 30):
        return [{"id": "FN-1", "name": "charge_card"}]

    def get_context_for_keywords(self, keywords, limit: int = 25) -> Subgraph:
        return self.get_subgraph()

    def get_architecture_snapshot(self, limit: int = 50):
        return []

    def analyze_impact(self, node_id: str, max_depth: int = 6) -> ImpactAnalysisResult:
        if node_id == "MISSING":
            raise KnowledgeGraphError("Node 'MISSING' was not found in the knowledge graph.")
        return ImpactAnalysisResult(
            root_id=node_id,
            root_label="Requirement",
            max_depth=max_depth,
            total_impacted=3,
            regeneration_plan=["Update endpoint", "Regenerate code", "Re-run tests"],
        )

    def upsert_node(self, *_args, **_kwargs) -> None:
        return None

    def upsert_relationship(self, *_args, **_kwargs) -> None:
        return None

    def close(self) -> None:
        return None


class _FakeRAG:
    def health_check(self) -> dict[str, Any]:
        return {"status": "ok", "mode": "http"}

    def get_stats(self) -> dict[str, Any]:
        return {"prefix": "mas_kg", "collections": {"requirements": 1, "code": 2, "docs": 1}, "total_chunks": 4}

    def retrieve(self, query: str, collection_key=None, n_results: int = 5):
        return [
            RetrievedChunk(
                chunk_id="chk-1",
                collection=collection_key or "requirements",
                text=f"Match for {query}",
                metadata={"source": "checkout.md"},
                distance=0.1,
                score=0.91,
            )
        ]

    def format_context(self, chunks) -> str:
        return ""

    def index_text(self, collection_key, text, *, source, doc_type="document", run_id=None) -> int:
        return 1

    def index_code_file(self, file_path, code, *, run_id=None) -> int:
        return 2

    def index_artifact(self, *_args, **_kwargs) -> int:
        return 1


class _PassingSandbox:
    def run_pytest(self, files, test_files=(), workspace_dir=None) -> SandboxResult:
        return SandboxResult(exit_code=0, passed=True, total_tests=1, passed_count=1, coverage_pct=92.0)

    @staticmethod
    def to_qa_report(result: SandboxResult) -> QAReport:
        return DockerSandboxRunner.to_qa_report(result)


def _fake_step_runner(agent_key: str, _payload: Any, _iteration: int):
    if agent_key == "requirements":
        return RequirementsOutput(
            feature_summary="Checkout reqs",
            requirements=[RequirementNodeSpec(id="REQ-1", title="Checkout", description="Accept card/UPI")],
        )
    if agent_key == "architect":
        return ArchitectOutput(
            architecture_summary="Checkout arch",
            openapi_yaml="openapi: 3.1.0\n",
        )
    if agent_key == "developer":
        return DeveloperOutput(
            summary="Checkout code",
            files=[GeneratedFile(path="app/main.py", content="print('checkout')", language="python")],
        )
    if agent_key == "qa":
        return QAOutput(
            summary="Checkout tests",
            test_files=[GeneratedFile(path="tests/test_main.py", content="def test_ok(): assert True", language="python")],
            report=QAReport(passed=True),
        )
    return DevOpsDocsOutput(
        summary="Checkout docs",
        readme_md="# Checkout",
        api_md="# API",
        swagger_html="<html>Swagger</html>",
        dockerfile="FROM python:3.11-slim",
        docker_compose_yml="services: {}",
        github_actions_yml="name: CI",
    )


def _build_client(tmp_path: Path) -> TestClient:
    settings = Settings(runs_dir=str(tmp_path), max_qa_retries=2)
    kg = _FakeKG()
    rag = _FakeRAG()
    store = RunArtifactStore(tmp_path)
    manager = RunManager(
        settings=settings,
        artifact_store=store,
        orchestrator_factory=lambda on_event: SoftwareEngineeringOrchestrator(
            settings=settings,
            kg=kg,
            rag=rag,
            sandbox=_PassingSandbox(),
            artifact_store=store,
            step_runner=_fake_step_runner,
            on_event=on_event,
        ),
    )
    app = create_app(settings=settings, run_manager=manager, kg_service=kg, rag_service=rag)
    return TestClient(app)


def test_health_and_agents(tmp_path: Path) -> None:
    client = _build_client(tmp_path)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["services"]["neo4j"]["status"] == "ok"
    assert health.json()["services"]["chromadb"]["status"] == "ok"

    agents = client.get("/api/v1/agents")
    assert agents.status_code == 200
    assert len(agents.json()) == 5


def test_run_lifecycle_artifacts_events_sse_and_zip(tmp_path: Path) -> None:
    client = _build_client(tmp_path)
    resp = client.post(
        "/api/v1/runs",
        json={
            "prompt": "Build an e-commerce checkout system with card and UPI payments.",
            "project_name": "checkout-api",
        },
    )
    assert resp.status_code == 202
    run_id = resp.json()["run_id"]

    # Poll until the background worker completes.
    detail = None
    for _ in range(40):
        detail_resp = client.get(f"/api/v1/runs/{run_id}")
        assert detail_resp.status_code == 200
        detail = detail_resp.json()
        if detail["status"] == "completed":
            break
        time.sleep(0.05)

    assert detail is not None and detail["status"] == "completed"
    assert detail["passed"] is True
    assert detail["metrics"]["test_pass_rate"] == 100.0

    # Runs list
    runs = client.get("/api/v1/runs").json()
    assert any(r["run_id"] == run_id for r in runs)

    # Events & SSE stream
    events = client.get(f"/api/v1/runs/{run_id}/events").json()
    assert any(e["event"] == "run_finished" for e in events)
    sse = client.get(f"/api/v1/runs/{run_id}/stream")
    assert sse.status_code == 200
    assert "data:" in sse.text

    # Artifacts & ZIP download
    artifacts = client.get(f"/api/v1/runs/{run_id}/artifacts").json()
    paths = [f["path"] for f in artifacts["files"]]
    assert "app/main.py" in paths
    assert "README.md" in paths

    dl = client.get(f"/api/v1/runs/{run_id}/download")
    assert dl.status_code == 200
    assert dl.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(dl.content)) as zf:
        assert "app/main.py" in zf.namelist()
        assert "docs/API.md" in zf.namelist()

    # Unknown run returns 404
    assert client.get("/api/v1/runs/does-not-exist").status_code == 404


def test_graph_and_impact_endpoints(tmp_path: Path) -> None:
    client = _build_client(tmp_path)
    assert "Requirement" in client.get("/api/v1/graph/schema").json()["nodes"]
    assert client.get("/api/v1/graph/stats").json()["total_nodes"] == 1
    assert len(client.get("/api/v1/graph/subgraph").json()["nodes"]) == 1
    assert client.get("/api/v1/graph/traceability").json()[0]["is_verified"] is True
    assert client.get("/api/v1/graph/coverage").json()["coverage_pct"] == 100.0
    assert client.get("/api/v1/graph/reusable-functions?keywords=charge").json()[0]["name"] == "charge_card"
    assert client.post("/api/v1/graph/context", json={"keywords": ["checkout"]}).status_code == 200

    impact = client.get("/api/v1/graph/impact/REQ-1")
    assert impact.status_code == 200
    assert impact.json()["total_impacted"] == 3
    assert client.get("/api/v1/graph/impact/MISSING").status_code == 404


def test_rag_endpoints(tmp_path: Path) -> None:
    client = _build_client(tmp_path)
    assert client.get("/api/v1/rag/stats").json()["total_chunks"] == 4

    search = client.post("/api/v1/rag/search", json={"query": "UPI payment", "collection": "requirements"})
    assert search.status_code == 200
    assert search.json()["count"] == 1

    indexed = client.post(
        "/api/v1/rag/index",
        json={"collection": "code", "source": "pay.py", "content": "def pay(): pass"},
    )
    assert indexed.status_code == 200
    assert indexed.json()["chunks_indexed"] == 2


def test_delete_single_run_and_clear_history(tmp_path: Path) -> None:
    client = _build_client(tmp_path)

    def _run_one(name: str) -> str:
        resp = client.post("/api/v1/runs", json={"prompt": f"Build {name} service.", "project_name": name})
        assert resp.status_code == 202
        rid = resp.json()["run_id"]
        for _ in range(40):
            if client.get(f"/api/v1/runs/{rid}").json()["status"] == "completed":
                time.sleep(0.05)  # allow daemon thread to exit finally block
                return rid
            time.sleep(0.05)
        raise AssertionError(f"Run {rid} did not finish")

    r1 = _run_one("svc-one")
    r2 = _run_one("svc-two")
    r3 = _run_one("svc-three")

    # Delete a single run
    del_resp = client.delete(f"/api/v1/runs/{r1}")
    assert del_resp.status_code == 200
    assert del_resp.json() == {"deleted": True, "run_id": r1}
    assert client.get(f"/api/v1/runs/{r1}").status_code == 404
    assert client.delete(f"/api/v1/runs/{r1}").status_code == 404

    # Clear remaining history
    clear_resp = client.delete("/api/v1/runs")
    assert clear_resp.status_code == 200
    assert clear_resp.json() == {"deleted": 2, "skipped_active": 0}
    assert client.get("/api/v1/runs").json() == []
    assert client.get(f"/api/v1/runs/{r2}").status_code == 404
    assert client.get(f"/api/v1/runs/{r3}").status_code == 404


def test_stop_resume_and_rebuild_endpoints(tmp_path: Path) -> None:
    settings = Settings(runs_dir=str(tmp_path), max_qa_retries=2)
    kg = _FakeKG()
    rag = _FakeRAG()
    store = RunArtifactStore(tmp_path)
    gate = threading.Event()
    calls: list[str] = []

    def _gated_step_runner(agent_key: str, payload: Any, iteration: int) -> Any:
        calls.append(f"{agent_key}#{iteration}")
        if agent_key == "requirements" and not gate.is_set():
            gate.wait(timeout=3)
        return _fake_step_runner(agent_key, payload, iteration)

    manager = RunManager(
        settings=settings,
        artifact_store=store,
        orchestrator_factory=lambda on_event, cancel_event=None, pause_event=None: SoftwareEngineeringOrchestrator(
            settings=settings,
            kg=kg,
            rag=rag,
            sandbox=_PassingSandbox(),
            artifact_store=store,
            step_runner=_gated_step_runner,
            on_event=on_event,
            cancel_event=cancel_event,
            pause_event=pause_event,
        ),
    )
    app = create_app(settings=settings, run_manager=manager, kg_service=kg, rag_service=rag)
    client = TestClient(app)

    # Start & stop cooperatively
    created = client.post("/api/v1/runs", json={"prompt": "Build a notes service.", "project_name": "notes"})
    assert created.status_code == 202
    rid = created.json()["run_id"]
    time.sleep(0.1)

    stop_resp = client.post(f"/api/v1/runs/{rid}/stop")
    assert stop_resp.status_code == 200
    assert stop_resp.json()["status"] == "stopping"
    gate.set()

    for _ in range(40):
        if client.get(f"/api/v1/runs/{rid}").json()["status"] == "stopped":
            break
        time.sleep(0.05)
    assert client.get(f"/api/v1/runs/{rid}").json()["status"] == "stopped"
    assert store.load_json(rid, "01_requirements.json") is not None
    assert store.load_json(rid, "02_architect.json") is None

    # Resume skips cached requirements checkpoint!
    calls.clear()
    resume_resp = client.post(f"/api/v1/runs/{rid}/resume")
    assert resume_resp.status_code == 202
    for _ in range(40):
        if client.get(f"/api/v1/runs/{rid}").json()["status"] == "completed":
            break
        time.sleep(0.05)
    assert client.get(f"/api/v1/runs/{rid}").json()["status"] == "completed"
    assert not any(c.startswith("requirements") for c in calls)
    assert any(c.startswith("architect") for c in calls)

    # Rebuild creates a brand-new run with the same project name
    rebuild_resp = client.post(f"/api/v1/runs/{rid}/rebuild")
    assert rebuild_resp.status_code == 202
    new_rid = rebuild_resp.json()["run_id"]
    assert new_rid != rid
    for _ in range(40):
        if client.get(f"/api/v1/runs/{new_rid}").json()["status"] == "completed":
            break
        time.sleep(0.05)
    assert client.get(f"/api/v1/runs/{new_rid}").json()["status"] == "completed"
    assert client.get(f"/api/v1/runs/{new_rid}").json()["project_name"] == "notes"


def test_pause_and_resume_endpoint(tmp_path: Path) -> None:
    settings = Settings(runs_dir=str(tmp_path), max_qa_retries=2)
    kg = _FakeKG()
    rag = _FakeRAG()
    store = RunArtifactStore(tmp_path)
    gate = threading.Event()

    def _gated_step_runner(agent_key: str, payload: Any, iteration: int) -> Any:
        if agent_key == "requirements" and not gate.is_set():
            gate.wait(timeout=3)
        return _fake_step_runner(agent_key, payload, iteration)

    manager = RunManager(
        settings=settings,
        artifact_store=store,
        orchestrator_factory=lambda on_event, cancel_event=None, pause_event=None: SoftwareEngineeringOrchestrator(
            settings=settings,
            kg=kg,
            rag=rag,
            sandbox=_PassingSandbox(),
            artifact_store=store,
            step_runner=_gated_step_runner,
            on_event=on_event,
            cancel_event=cancel_event,
            pause_event=pause_event,
        ),
    )
    app = create_app(settings=settings, run_manager=manager, kg_service=kg, rag_service=rag)
    client = TestClient(app)

    created = client.post("/api/v1/runs", json={"prompt": "Build a blog API.", "project_name": "blog"})
    rid = created.json()["run_id"]
    time.sleep(0.1)

    pause_resp = client.post(f"/api/v1/runs/{rid}/pause")
    assert pause_resp.status_code == 200
    assert pause_resp.json()["status"] == "pausing"
    gate.set()

    for _ in range(40):
        if client.get(f"/api/v1/runs/{rid}").json()["status"] == "paused":
            break
        time.sleep(0.05)
    assert client.get(f"/api/v1/runs/{rid}").json()["status"] == "paused"

    resume_resp = client.post(f"/api/v1/runs/{rid}/resume")
    assert resume_resp.status_code == 202
    for _ in range(40):
        if client.get(f"/api/v1/runs/{rid}").json()["status"] == "completed":
            break
        time.sleep(0.05)
    assert client.get(f"/api/v1/runs/{rid}").json()["status"] == "completed"
