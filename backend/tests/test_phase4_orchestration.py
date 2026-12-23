"""Unit tests for Phase 4 Docker sandbox, artifact store, tasks, and QA feedback loop."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest

from agents.definitions import create_all_agents
from agents.schemas import (
    APIEndpointSpec,
    ArchitectInput,
    ArchitectOutput,
    DeveloperInput,
    DeveloperOutput,
    DevOpsDocsInput,
    DevOpsDocsOutput,
    GeneratedFile,
    QAFailureItem,
    QAInput,
    QAOutput,
    QAReport,
    RequirementNodeSpec,
    RequirementsInput,
    RequirementsOutput,
    ServiceSpec,
    TestCaseSpec,
    UserStorySpec,
)
from app.config import Settings
from crew.artifacts import RunArtifactStore
from crew.orchestrator import SoftwareEngineeringOrchestrator
from crew.tasks import (
    build_architect_task,
    build_developer_task,
    build_devops_docs_task,
    build_qa_task,
    build_requirements_task,
)
from graph.schema import RelationshipType, Subgraph
from sandbox.runner import (
    DockerSandboxRunner,
    SandboxError,
    SandboxResult,
    parse_pytest_output,
    safe_resolve_relative_path,
)


class _RecordingKG:
    def __init__(self) -> None:
        self.nodes: list[tuple[Any, str, dict[str, Any]]] = []
        self.edges: list[tuple[Any, str, Any, Any, str]] = []

    def get_context_for_keywords(self, keywords: list[str], limit: int = 20) -> Subgraph:
        return Subgraph()

    def get_architecture_snapshot(self, limit: int = 50) -> list[dict[str, Any]]:
        return []

    def find_reusable_functions(self, keywords: list[str] | None = None, limit: int = 40):
        return []

    def upsert_node(self, label: Any, node_id: str, properties: dict[str, Any]) -> None:
        self.nodes.append((label, node_id, properties))

    def upsert_relationship(
        self,
        source_label: Any,
        source_id: str,
        rel_type: Any,
        target_label: Any,
        target_id: str,
        properties: dict[str, Any] | None = None,
        *,
        merge_endpoints: bool = False,
    ) -> None:
        self.edges.append((source_label, source_id, rel_type, target_label, target_id))

    def get_traceability_coverage(self, run_id: str | None = None) -> dict[str, Any]:
        req_ids = {nid for label, nid, _ in self.nodes if str(label) == "Requirement"}
        verified = {
            dst
            for _sl, _sid, rel, _tl, dst in self.edges
            if rel == RelationshipType.VERIFIES and dst in req_ids
        }
        pct = round((len(verified) / len(req_ids)) * 100.0, 2) if req_ids else 0.0
        return {"total_requirements": len(req_ids), "verified_requirements": len(verified), "coverage_pct": pct}


class _RecordingRAG:
    def __init__(self) -> None:
        self.indexed: list[tuple[str, str, str]] = []

    def retrieve(self, query: str, n_results: int = 5):
        return []

    def format_context(self, chunks) -> str:
        return ""

    def index_artifact(self, run_id: str, artifact_type: str, path: str, content: str) -> int:
        self.indexed.append((run_id, artifact_type, path))
        return 1


class _SequenceSandbox:
    def __init__(self, results: list[SandboxResult]) -> None:
        self._results = list(results)
        self.calls = 0

    def run_pytest(self, files, test_files=(), workspace_dir=None) -> SandboxResult:
        res = self._results[min(self.calls, len(self._results) - 1)]
        self.calls += 1
        return res

    @staticmethod
    def to_qa_report(result: SandboxResult) -> QAReport:
        return DockerSandboxRunner.to_qa_report(result)


class _FakeContainer:
    def __init__(self, status_code: int = 0, stdout: bytes = b"2 passed in 0.10s\nTOTAL 20 2 90%\n") -> None:
        self.status_code = status_code
        self.stdout = stdout
        self.killed = False
        self.removed = False
        self.started = False
        self.archived_to: list[str] = []

    def put_archive(self, path: str, data: bytes) -> bool:
        self.archived_to.append(path)
        return True

    def start(self) -> None:
        self.started = True

    def wait(self, timeout: int = 60) -> dict[str, int]:
        return {"StatusCode": self.status_code}

    def kill(self) -> None:
        self.killed = True

    def logs(self, stdout: bool = True, stderr: bool = False) -> bytes:
        return self.stdout if stdout else b""

    def remove(self, force: bool = True) -> None:
        self.removed = True


class _FakeDockerClient:
    def __init__(self, container: _FakeContainer) -> None:
        self.container = container
        self.captured_kwargs: dict[str, Any] = {}

        class _Containers:
            def __init__(inner_self) -> None:
                pass

            def create(inner_self, **kwargs: Any) -> _FakeContainer:
                self.captured_kwargs = kwargs
                return self.container

            def run(inner_self, **kwargs: Any) -> _FakeContainer:
                self.captured_kwargs = kwargs
                return self.container

        self.containers = _Containers()


def _make_step_runner(seen_feedback: list[QAReport | None]):
    req = RequirementNodeSpec(
        id="REQ-CHECKOUT-001",
        title="Card & UPI Checkout",
        description="Accept card and UPI, deduct stock, send invoice.",
        priority="high",
        acceptance_criteria=["Supports UPI", "Deducts stock"],
    )
    story = UserStorySpec(
        id="US-CHECKOUT-001",
        requirement_id=req.id,
        title="Pay with UPI",
        as_a="buyer",
        i_want="to pay with UPI",
        so_that="my order completes",
    )
    arch = ArchitectOutput(
        architecture_summary="Checkout service architecture",
        openapi_yaml="openapi: 3.1.0\ninfo:\n  title: Checkout\n  version: 1.0.0\n",
        services=[ServiceSpec(id="SVC-CHECKOUT", name="CheckoutService")],
        endpoints=[
            APIEndpointSpec(
                id="EP-CHECKOUT",
                service_id="SVC-CHECKOUT",
                method="POST",
                path="/api/v1/checkout",
                summary="Checkout",
            )
        ],
    )

    def runner(agent_key: str, payload: Any, iteration: int):
        if agent_key == "requirements":
            return RequirementsOutput(
                feature_summary="Checkout requirements",
                requirements=[req],
                user_stories=[story],
            )
        if agent_key == "architect":
            return arch
        if agent_key == "developer":
            seen_feedback.append(payload.qa_feedback)
            return DeveloperOutput(
                summary=f"Implementation attempt {iteration}",
                files=[
                    GeneratedFile(
                        path="app/checkout.py",
                        content=f"ITERATION = {iteration}\ndef checkout(method: str) -> bool:\n    return method in {{'card', 'upi'}}\n",
                        language="python",
                    )
                ],
            )
        if agent_key == "qa":
            return QAOutput(
                summary=f"Tests attempt {iteration}",
                test_files=[
                    GeneratedFile(
                        path="tests/test_checkout.py",
                        content="def test_upi():\n    assert True\n",
                        language="python",
                    )
                ],
                test_cases=[
                    TestCaseSpec(
                        id="TC-CHECKOUT-001",
                        name="test_upi",
                        file_path="tests/test_checkout.py",
                        requirement_ids=[req.id],
                    )
                ],
                report=QAReport(passed=False),
            )
        if agent_key == "devops_docs":
            return DevOpsDocsOutput(
                summary="Docs & CI generated",
                readme_md="# Checkout Service",
                api_md="# API Reference",
                swagger_html="<html>Swagger</html>",
                dockerfile="FROM python:3.11-slim",
                docker_compose_yml="services: {}",
                github_actions_yml="name: CI",
            )
        raise ValueError(agent_key)

    return runner


# --- Sandbox & Security Tests ---


def test_path_traversal_blocked(tmp_path: Path) -> None:
    assert safe_resolve_relative_path(tmp_path, "app/main.py").name == "main.py"
    with pytest.raises(SandboxError):
        safe_resolve_relative_path(tmp_path, "../escape.py")
    with pytest.raises(SandboxError):
        safe_resolve_relative_path(tmp_path, "/etc/passwd")


def test_parse_pytest_output_counts_coverage_and_failures() -> None:
    stdout = (
        "FAILED tests/test_checkout.py::test_upi - AssertionError: expected 201 got 400\n"
        "TOTAL                                  42      6    86%\n"
        "1 failed, 3 passed in 0.42s\n"
    )
    parsed = parse_pytest_output(stdout, "", exit_code=1)
    assert parsed["total_tests"] == 4
    assert parsed["passed_count"] == 3
    assert parsed["failed_count"] == 1
    assert parsed["coverage_pct"] == 86.0
    assert parsed["failures"][0].test_name == "test_upi"


def test_docker_sandbox_applies_resource_and_network_limits(tmp_path: Path) -> None:
    container = _FakeContainer()
    docker_client = _FakeDockerClient(container)
    runner = DockerSandboxRunner(
        settings=Settings(
            sandbox_enabled=True,
            sandbox_network_disabled=True,
            sandbox_memory_limit="256m",
            sandbox_cpu_limit=0.5,
        ),
        docker_client=docker_client,
    )
    res = runner.run_pytest(
        [GeneratedFile(path="app.py", content="x = 1\n", language="python")],
        workspace_dir=tmp_path,
    )
    assert res.passed is True
    assert res.coverage_pct == 90.0
    assert container.started is True
    assert container.archived_to == ["/workspace"]
    assert container.removed is True
    assert docker_client.captured_kwargs["network_disabled"] is True
    assert docker_client.captured_kwargs["mem_limit"] == "256m"
    assert docker_client.captured_kwargs["nano_cpus"] == 500_000_000
    assert docker_client.captured_kwargs["cap_drop"] == ["ALL"]


def test_docker_sandbox_disabled_never_executes_on_host() -> None:
    runner = DockerSandboxRunner(settings=Settings(sandbox_enabled=False))
    res = runner.run_pytest([GeneratedFile(path="app.py", content="raise RuntimeError()", language="python")])
    assert res.passed is False
    assert res.mode == "disabled"


# --- Artifact Store Test ---


def test_artifact_store_persists_events_files_and_zip(tmp_path: Path) -> None:
    store = RunArtifactStore(tmp_path)
    store.save_metadata("run-zip", {"run_id": "run-zip", "status": "completed"})
    store.append_event("run-zip", "run_started", {"prompt": "Checkout"})
    store.save_workspace_files(
        "run-zip", [GeneratedFile(path="app/main.py", content="print('ok')", language="python")]
    )

    assert len(store.read_events("run-zip")) == 1
    assert store.list_workspace_files("run-zip")[0]["path"] == "app/main.py"

    zip_path = store.create_run_zip("run-zip")
    with zipfile.ZipFile(zip_path) as zf:
        assert "app/main.py" in zf.namelist()
        assert "_run/metadata.json" in zf.namelist()


# --- Orchestrator Tests ---


def test_orchestrator_closed_feedback_loop_fail_then_pass(tmp_path: Path) -> None:
    seen_feedback: list[QAReport | None] = []
    kg = _RecordingKG()
    rag = _RecordingRAG()
    sandbox = _SequenceSandbox(
        [
            SandboxResult(
                exit_code=1,
                passed=False,
                total_tests=2,
                passed_count=1,
                failed_count=1,
                coverage_pct=65.0,
                failures=[QAFailureItem(test_name="test_upi", message="UPI rejected")],
            ),
            SandboxResult(
                exit_code=0,
                passed=True,
                total_tests=2,
                passed_count=2,
                failed_count=0,
                coverage_pct=94.0,
            ),
        ]
    )
    events: list[str] = []
    orchestrator = SoftwareEngineeringOrchestrator(
        settings=Settings(runs_dir=str(tmp_path), max_qa_retries=3),
        kg=kg,
        rag=rag,
        sandbox=sandbox,
        step_runner=_make_step_runner(seen_feedback),
        on_event=lambda event, _data: events.append(event),
    )

    res = orchestrator.run(
        "Build an e-commerce checkout system accepting card and UPI payments",
        run_id="run-loop",
        project_name="checkout-demo",
    )

    assert res.status == "completed"
    assert res.passed is True
    assert res.iterations == 2
    assert seen_feedback[0] is None
    assert seen_feedback[1] is not None and seen_feedback[1].failures[0].test_name == "test_upi"
    assert "qa_failed" in events and "qa_passed" in events
    assert res.devops_docs is not None
    assert res.metrics["test_pass_rate"] == 100.0
    assert res.metrics["iterations_to_pass"] == 2
    assert res.metrics["traceability_coverage_pct"] == 100.0

    # Verify TestCase-[:VERIFIES]->Requirement edge committed only on pass.
    verifies = [e for e in kg.edges if e[2] == RelationshipType.VERIFIES]
    assert len(verifies) == 1
    assert verifies[0][1] == "TC-CHECKOUT-001"
    assert verifies[0][4] == "REQ-CHECKOUT-001"


def test_orchestrator_stops_at_retry_limit_without_false_verifies(tmp_path: Path) -> None:
    seen_feedback: list[QAReport | None] = []
    kg = _RecordingKG()
    sandbox = _SequenceSandbox(
        [
            SandboxResult(exit_code=1, passed=False, total_tests=1, failed_count=1),
            SandboxResult(exit_code=1, passed=False, total_tests=1, failed_count=1),
        ]
    )
    orchestrator = SoftwareEngineeringOrchestrator(
        settings=Settings(runs_dir=str(tmp_path), max_qa_retries=2),
        kg=kg,
        rag=_RecordingRAG(),
        sandbox=sandbox,
        step_runner=_make_step_runner(seen_feedback),
    )

    res = orchestrator.run("Build checkout", run_id="run-exhaust", max_retries=2)
    assert res.status == "failed_qa"
    assert res.passed is False
    assert res.iterations == 2
    assert res.devops_docs is None
    assert [e for e in kg.edges if e[2] == RelationshipType.VERIFIES] == []


def test_crewai_task_builders_bind_pydantic_outputs() -> None:
    from crewai import LLM

    dummy_llm = LLM(model="gemini/gemini-3.5-flash-lite", api_key="dummy-not-called")
    agents = create_all_agents(
        settings=Settings(crew_verbose=False),
        kg=_RecordingKG(),
        rag=_RecordingRAG(),
        llm=dummy_llm,
    )
    arch = ArchitectOutput(architecture_summary="Arch")
    tasks = [
        build_requirements_task(agents["requirements"], RequirementsInput(run_id="r", user_prompt="p")),
        build_architect_task(agents["architect"], ArchitectInput(run_id="r")),
        build_developer_task(agents["developer"], DeveloperInput(run_id="r", architecture=arch)),
        build_qa_task(agents["qa"], QAInput(run_id="r")),
        build_devops_docs_task(
            agents["devops_docs"],
            DevOpsDocsInput(run_id="r", project_name="demo", test_report=QAReport(passed=True)),
        ),
    ]
    assert [t.output_pydantic for t in tasks] == [
        RequirementsOutput,
        ArchitectOutput,
        DeveloperOutput,
        QAOutput,
        DevOpsDocsOutput,
    ]


def test_orchestrator_skips_sandbox_safely_when_allowed(tmp_path: Path) -> None:
    seen_feedback: list[QAReport | None] = []
    kg = _RecordingKG()
    rag = _RecordingRAG()
    events: list[str] = []
    orchestrator = SoftwareEngineeringOrchestrator(
        settings=Settings(
            runs_dir=str(tmp_path),
            sandbox_enabled=False,
            sandbox_allow_skip=True,
        ),
        kg=kg,
        rag=rag,
        artifact_store=RunArtifactStore(tmp_path),
        step_runner=_make_step_runner(seen_feedback),
        on_event=lambda event, _data: events.append(event),
    )

    res = orchestrator.run("Build todo service", run_id="run-skip-sandbox", max_retries=3)
    assert res.status == "completed"
    assert res.passed is False
    assert res.metrics["sandbox_skipped"] is True
    assert res.devops_docs is not None
    assert "sandbox_skipped" in events
    # Never emits fake VERIFIES edges when tests were not executed.
    assert [e for e in kg.edges if e[2] == RelationshipType.VERIFIES] == []
