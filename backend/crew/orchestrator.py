"""End-to-end CrewAI workflow orchestration with QA-to-Developer feedback loop."""

from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

from crewai import Crew, Process
from pydantic import BaseModel, Field

from agents.definitions import create_all_agents
from agents.schemas import (
    ArchitectInput,
    ArchitectOutput,
    DeveloperInput,
    DeveloperOutput,
    DevOpsDocsInput,
    DevOpsDocsOutput,
    GeneratedFile,
    GraphEdgeSpec,
    GraphNodeSpec,
    QAInput,
    QAOutput,
    QAReport,
    RequirementsInput,
    RequirementsOutput,
)
from agents.tools import build_agent_tools
from app.config import Settings, get_settings
from crew.artifacts import RunArtifactStore
from crew.tasks import (
    build_architect_task,
    build_developer_task,
    build_devops_docs_task,
    build_qa_task,
    build_requirements_task,
)
from graph.schema import NodeLabel, RelationshipType, describe_schema
from graph.service import KnowledgeGraphService
from rag.service import RAGService
from sandbox.runner import DockerSandboxRunner

logger = logging.getLogger(__name__)

RunStatus = Literal["pending", "running", "pausing", "paused", "stopping", "stopped", "completed", "failed_qa", "error"]
StepState = Literal["running", "completed", "failed", "skipped"]


class RunCancelledError(RuntimeError):
    """Raised cooperatively when a user requests stopping an active run."""

StepRunnerFn = Callable[[str, BaseModel, int], BaseModel]
EventCallback = Callable[[str, dict[str, Any]], None]


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _extract_keywords(prompt: str, max_words: int = 8) -> list[str]:
    stop = {
        "build",
        "create",
        "make",
        "with",
        "that",
        "from",
        "into",
        "this",
        "system",
        "service",
        "feature",
        "should",
        "must",
        "using",
        "and",
        "the",
        "for",
    }
    words = re.findall(r"[a-zA-Z]{3,}", prompt.lower())
    seen: list[str] = []
    for word in words:
        if word not in stop and word not in seen:
            seen.append(word)
        if len(seen) >= max_words:
            break
    return seen or ["feature"]


class AgentStepStatus(BaseModel):
    """Execution audit record for a single agent step (or feedback iteration)."""

    agent: str
    status: StepState
    iteration: int = 1
    started_at: str
    finished_at: str = ""
    duration_seconds: float = 0.0
    summary: str = ""
    error: str = ""


class WorkflowResult(BaseModel):
    """Complete result and evaluation metrics returned by a single pipeline run."""

    run_id: str
    status: RunStatus
    prompt: str
    project_name: str
    target_language: str = "python"
    target_framework: str = "fastapi"
    started_at: str
    finished_at: str = ""
    duration_seconds: float = 0.0
    iterations: int = 0
    max_retries: int = 3
    passed: bool = False
    error: str = ""
    requirements: RequirementsOutput | None = None
    architecture: ArchitectOutput | None = None
    developer: DeveloperOutput | None = None
    qa: QAOutput | None = None
    devops_docs: DevOpsDocsOutput | None = None
    steps: list[AgentStepStatus] = Field(default_factory=list)
    generated_files: list[GeneratedFile] = Field(default_factory=list)
    graph_commits: dict[str, int] = Field(default_factory=lambda: {"nodes": 0, "edges": 0})
    metrics: dict[str, Any] = Field(default_factory=dict)


class SoftwareEngineeringOrchestrator:
    """Runs the 5-agent workflow with Neo4j memory, RAG, Docker sandbox, and retry loop."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        kg: Any | None = None,
        rag: Any | None = None,
        sandbox: Any | None = None,
        artifact_store: RunArtifactStore | None = None,
        step_runner: StepRunnerFn | None = None,
        on_event: EventCallback | None = None,
        cancel_event: threading.Event | None = None,
        pause_event: threading.Event | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.kg = kg
        self.rag = rag
        self.sandbox = sandbox
        self.artifact_store = artifact_store or RunArtifactStore(self.settings.runs_path)
        self._step_runner = step_runner
        self._on_event = on_event
        self._cancel_event = cancel_event
        self._pause_event = pause_event
        self._agents: dict[str, Any] | None = None

    def _check_cancelled(self) -> None:
        if self._cancel_event is not None and self._cancel_event.is_set():
            raise RunCancelledError("Run stopped by user.")

    def _wait_if_paused(self, result: WorkflowResult) -> None:
        """Pause cooperatively between steps until resumed or stopped."""
        self._check_cancelled()
        if self._pause_event is None or not self._pause_event.is_set():
            return
        result.status = "paused"
        self._persist_state(result)
        self._emit(
            result.run_id,
            "run_paused",
            {"message": "Run paused. Click Resume to continue or Stop to abort."},
        )
        while self._pause_event.is_set():
            self._check_cancelled()
            time.sleep(0.2)
        self._check_cancelled()
        result.status = "running"
        self._persist_state(result)
        self._emit(result.run_id, "run_resumed", {"message": "Run resumed."})

    def _emit(self, run_id: str, event_type: str, payload: dict[str, Any]) -> None:
        self.artifact_store.append_event(run_id, event_type, payload)
        if self._on_event is not None:
            self._on_event(event_type, {"run_id": run_id, **payload})

    def _get_agents(self) -> dict[str, Any]:
        if self._agents is None:
            self._agents = create_all_agents(
                settings=self.settings,
                kg=self.kg,
                rag=self.rag,
            )
        return self._agents

    def _get_kg(self) -> Any:
        if self.kg is None:
            self.kg = KnowledgeGraphService(settings=self.settings)
        return self.kg

    def _get_rag(self) -> Any:
        if self.rag is None:
            self.rag = RAGService(settings=self.settings)
        return self.rag

    def _get_sandbox(self) -> Any:
        if self.sandbox is None:
            self.sandbox = DockerSandboxRunner(settings=self.settings)
        return self.sandbox

    def _run_crew_step(self, agent_key: str, input_payload: BaseModel, iteration: int) -> BaseModel:
        """Execute a single agent step via a CrewAI sequential Crew (or injected fake runner)."""
        if self._step_runner is not None:
            return self._step_runner(agent_key, input_payload, iteration)

        agents = self._get_agents()
        agent = agents[agent_key]

        if agent_key == "requirements":
            task = build_requirements_task(agent, input_payload)  # type: ignore[arg-type]
            expected_model: type[BaseModel] = RequirementsOutput
        elif agent_key == "architect":
            task = build_architect_task(agent, input_payload)  # type: ignore[arg-type]
            expected_model = ArchitectOutput
        elif agent_key == "developer":
            task = build_developer_task(agent, input_payload)  # type: ignore[arg-type]
            expected_model = DeveloperOutput
        elif agent_key == "qa":
            task = build_qa_task(agent, input_payload)  # type: ignore[arg-type]
            expected_model = QAOutput
        elif agent_key == "devops_docs":
            task = build_devops_docs_task(agent, input_payload)  # type: ignore[arg-type]
            expected_model = DevOpsDocsOutput
        else:
            raise ValueError(f"Unknown agent key: {agent_key}")

        crew = Crew(
            agents=[agent],
            tasks=[task],
            process=Process.sequential,
            verbose=self.settings.crew_verbose,
        )
        result = crew.kickoff()

        if getattr(result, "pydantic", None) is not None:
            return result.pydantic  # type: ignore[no-any-return]
        if getattr(result, "json_dict", None):
            return expected_model.model_validate(result.json_dict)
        return expected_model.model_validate_json(str(result.raw))

    def _commit_graph_items(
        self,
        run_id: str,
        nodes: list[GraphNodeSpec],
        edges: list[GraphEdgeSpec],
        counts: dict[str, int],
    ) -> None:
        """Persist validated nodes and relationships to Neo4j safely."""
        if not nodes and not edges:
            return
        try:
            kg = self._get_kg()
            for node in nodes:
                props = {**node.properties, "run_id": run_id}
                kg.upsert_node(node.label, node.id, props)
                counts["nodes"] += 1
            for edge in edges:
                props = {**edge.properties, "run_id": run_id}
                kg.upsert_relationship(
                    edge.source_label,
                    edge.source_id,
                    edge.type,
                    edge.target_label,
                    edge.target_id,
                    props,
                    merge_endpoints=True,
                )
                counts["edges"] += 1
        except Exception as exc:
            logger.warning("Knowledge graph commit warning for run %s: %s", run_id, exc)
            self._emit(run_id, "graph_warning", {"error": str(exc)})

    def _index_rag_artifact(self, run_id: str, artifact_type: str, path: str, content: str) -> None:
        if not content.strip():
            return
        try:
            self._get_rag().index_artifact(run_id, artifact_type, path, content)
        except Exception as exc:
            logger.warning("RAG indexing warning for %s (%s): %s", run_id, path, exc)

    def _lookup_initial_context(self, keywords: list[str], prompt: str) -> tuple[dict[str, Any], str]:
        graph_ctx: dict[str, Any] = {"nodes": [], "edges": []}
        rag_ctx = ""
        try:
            graph_ctx = self._get_kg().get_context_for_keywords(keywords, limit=20).model_dump()
        except Exception as exc:
            logger.warning("Initial graph context lookup skipped: %s", exc)
        try:
            rag = self._get_rag()
            chunks = rag.retrieve(prompt, n_results=5)
            rag_ctx = rag.format_context(chunks)
        except Exception as exc:
            logger.warning("Initial RAG lookup skipped: %s", exc)
        return graph_ctx, rag_ctx

    def _safe_architecture_snapshot(self) -> list[dict[str, Any]]:
        try:
            return self._get_kg().get_architecture_snapshot(limit=50)
        except Exception:
            return []

    def _safe_reusable_functions(self, keywords: list[str]) -> list[dict[str, Any]]:
        try:
            return self._get_kg().find_reusable_functions(keywords=keywords, limit=40)
        except Exception:
            return []

    def _safe_traceability_coverage(self, run_id: str) -> float:
        try:
            cov = self._get_kg().get_traceability_coverage(run_id=run_id)
            return float(cov.get("coverage_pct", 0.0))
        except Exception:
            return 0.0

    def _execute_step(
        self,
        result: WorkflowResult,
        agent_key: str,
        payload: BaseModel,
        iteration: int = 1,
    ) -> BaseModel:
        step = AgentStepStatus(agent=agent_key, status="running", iteration=iteration, started_at=_utc_now())
        result.steps.append(step)
        self._emit(result.run_id, "step_started", {"agent": agent_key, "iteration": iteration})
        start = time.monotonic()

        try:
            self._check_cancelled()
            output = self._run_crew_step(agent_key, payload, iteration)
            step.status = "completed"
            step.summary = str(getattr(output, "summary", getattr(output, "feature_summary", getattr(output, "architecture_summary", ""))))
            return output
        except RunCancelledError:
            step.status = "skipped"
            step.error = "Stopped by user."
            raise
        except Exception as exc:
            step.status = "failed"
            step.error = str(exc)
            self._emit(result.run_id, "step_failed", {"agent": agent_key, "iteration": iteration, "error": str(exc)})
            raise
        finally:
            step.finished_at = _utc_now()
            step.duration_seconds = round(time.monotonic() - start, 3)
            self._emit(
                result.run_id,
                "step_completed"
                if step.status == "completed"
                else "step_stopped"
                if step.status == "skipped"
                else "step_errored",
                {
                    "agent": agent_key,
                    "iteration": iteration,
                    "status": step.status,
                    "duration_seconds": step.duration_seconds,
                    "summary": step.summary,
                    "message": "Stopped by user." if step.status == "skipped" else "",
                },
            )
            self._persist_state(result)

    def _persist_state(self, result: WorkflowResult) -> None:
        self.artifact_store.save_metadata(result.run_id, result.model_dump())

    def run(
        self,
        user_prompt: str,
        *,
        run_id: str | None = None,
        project_name: str = "generated-service",
        target_language: str = "python",
        target_framework: str = "fastapi",
        max_retries: int | None = None,
        resume: bool = False,
        initial_steps: list[dict[str, Any]] | None = None,
        initial_graph_commits: dict[str, int] | None = None,
        initial_duration_seconds: float = 0.0,
    ) -> WorkflowResult:
        """Execute (or resume) the multi-agent pipeline with closed QA feedback loop."""
        resolved_run_id = run_id or f"run-{uuid.uuid4().hex[:10]}"
        retries = max(1, int(max_retries if max_retries is not None else self.settings.max_qa_retries))
        overall_start = time.monotonic()

        prior_steps: list[AgentStepStatus] = []
        if resume and initial_steps:
            for item in initial_steps:
                if isinstance(item, dict) and item.get("status") == "completed":
                    try:
                        prior_steps.append(AgentStepStatus.model_validate(item))
                    except Exception:
                        continue

        result = WorkflowResult(
            run_id=resolved_run_id,
            status="running",
            prompt=user_prompt,
            project_name=project_name,
            target_language=target_language,
            target_framework=target_framework,
            started_at=_utc_now(),
            max_retries=retries,
            steps=prior_steps,
            graph_commits=dict(initial_graph_commits) if (resume and initial_graph_commits) else {"nodes": 0, "edges": 0},
        )
        self._persist_state(result)
        self._emit(
            resolved_run_id,
            "run_resumed" if resume else "run_started",
            {
                "prompt": user_prompt,
                "max_retries": retries,
                "message": "Resuming from saved checkpoints..." if resume else "",
            },
        )

        keywords = _extract_keywords(user_prompt)
        sandbox_skipped = False

        try:
            self._wait_if_paused(result)
            # --- Stage 0: Shared memory lookup ---
            self._emit(
                resolved_run_id,
                "context_lookup_started",
                {"message": "Loading Knowledge Graph and RAG context (first run may download the embedding model)..."},
            )
            graph_ctx, rag_ctx = self._lookup_initial_context(keywords, user_prompt)
            self._emit(
                resolved_run_id,
                "context_lookup_completed",
                {
                    "message": f"Loaded {len(graph_ctx.get('nodes', []))} graph nodes and "
                    f"{'RAG context' if rag_ctx else '0 RAG chunks'}."
                },
            )
            self._wait_if_paused(result)

            # --- Stage 1: Requirements Agent ---
            cached_req = self.artifact_store.load_json(resolved_run_id, "01_requirements.json") if resume else None
            if cached_req is not None:
                req_out = RequirementsOutput.model_validate(cached_req)
                self._emit(
                    resolved_run_id,
                    "step_resumed",
                    {"agent": "requirements", "message": "Loaded saved requirements checkpoint."},
                )
            else:
                req_out = self._execute_step(
                    result,
                    "requirements",
                    RequirementsInput(
                        run_id=resolved_run_id,
                        user_prompt=user_prompt,
                        existing_graph_context=graph_ctx,
                        rag_context=rag_ctx,
                    ),
                )  # type: ignore[assignment]
                self.artifact_store.save_json(resolved_run_id, "01_requirements.json", req_out.model_dump())

                req_nodes = list(req_out.requirement_nodes)
                if not req_nodes:
                    req_nodes = [
                        GraphNodeSpec(
                            id=r.id,
                            label=NodeLabel.REQUIREMENT,
                            properties={"title": r.title, "description": r.description, "priority": r.priority},
                        )
                        for r in req_out.requirements
                    ]
                self._commit_graph_items(resolved_run_id, req_nodes, req_out.edges, result.graph_commits)
                self._index_rag_artifact(
                    resolved_run_id,
                    "requirement",
                    f"runs/{resolved_run_id}/requirements.json",
                    req_out.model_dump_json(indent=2),
                )
            result.requirements = req_out
            self._wait_if_paused(result)

            # --- Stage 2: Architect Agent ---
            cached_arch = self.artifact_store.load_json(resolved_run_id, "02_architect.json") if resume else None
            if cached_arch is not None:
                arch_out = ArchitectOutput.model_validate(cached_arch)
                self._emit(
                    resolved_run_id,
                    "step_resumed",
                    {"agent": "architect", "message": "Loaded saved architecture checkpoint."},
                )
            else:
                arch_out = self._execute_step(
                    result,
                    "architect",
                    ArchitectInput(
                        run_id=resolved_run_id,
                        requirements=req_out.requirements,
                        user_stories=req_out.user_stories,
                        graph_schema=describe_schema(),
                        existing_architecture=self._safe_architecture_snapshot(),
                        rag_context=rag_ctx,
                    ),
                )  # type: ignore[assignment]
                self.artifact_store.save_json(resolved_run_id, "02_architect.json", arch_out.model_dump())
                self._commit_graph_items(resolved_run_id, arch_out.nodes, arch_out.edges, result.graph_commits)
                if arch_out.openapi_yaml:
                    self.artifact_store.save_workspace_files(
                        resolved_run_id,
                        [GeneratedFile(path="openapi.yaml", content=arch_out.openapi_yaml, language="yaml")],
                    )
                    self._index_rag_artifact(resolved_run_id, "contract", "openapi.yaml", arch_out.openapi_yaml)
            result.architecture = arch_out
            self._wait_if_paused(result)

            # --- Stage 3 & 4: Closed Developer <-> QA Feedback Loop ---
            qa_feedback: QAReport | None = None
            dev_out: DeveloperOutput | None = None
            qa_out: QAOutput | None = None
            ws_dir = self.artifact_store.workspace_dir(resolved_run_id)
            start_iter = 1

            if resume:
                for iter_idx in range(1, retries + 1):
                    c_dev = self.artifact_store.load_json(resolved_run_id, f"03_developer_iter{iter_idx}.json")
                    c_qa = self.artifact_store.load_json(resolved_run_id, f"04_qa_iter{iter_idx}.json")
                    if c_qa is not None:
                        qa_out = QAOutput.model_validate(c_qa)
                        if c_dev is not None:
                            dev_out = DeveloperOutput.model_validate(c_dev)
                        if qa_out.report.passed:
                            result.passed = True
                            result.developer = dev_out
                            result.qa = qa_out
                            result.iterations = iter_idx
                            start_iter = retries + 1
                            break
                        qa_feedback = qa_out.report
                        start_iter = iter_idx + 1
                    elif c_dev is not None:
                        dev_out = DeveloperOutput.model_validate(c_dev)
                        start_iter = iter_idx
                        break
                    else:
                        start_iter = iter_idx
                        break
                if not result.passed and start_iter > retries:
                    retries = start_iter
                    result.max_retries = retries

            for iteration in range(start_iter, retries + 1):
                self._wait_if_paused(result)
                result.iterations = iteration

                cached_dev = (
                    self.artifact_store.load_json(resolved_run_id, f"03_developer_iter{iteration}.json")
                    if resume
                    else None
                )
                if cached_dev is not None and dev_out is not None and iteration == start_iter:
                    self._emit(
                        resolved_run_id,
                        "step_resumed",
                        {
                            "agent": "developer",
                            "iteration": iteration,
                            "message": f"Loaded saved developer checkpoint for iteration {iteration}.",
                        },
                    )
                else:
                    dev_out = self._execute_step(
                        result,
                        "developer",
                        DeveloperInput(
                            run_id=resolved_run_id,
                            target_language=target_language,
                            target_framework=target_framework,
                            architecture=arch_out,
                            related_subgraph=graph_ctx,
                            reusable_functions=self._safe_reusable_functions(keywords),
                            rag_context=rag_ctx,
                            qa_feedback=qa_feedback,
                            iteration=iteration,
                        ),
                        iteration=iteration,
                    )  # type: ignore[assignment]
                    self.artifact_store.save_json(
                        resolved_run_id, f"03_developer_iter{iteration}.json", dev_out.model_dump()
                    )
                    self.artifact_store.save_workspace_files(resolved_run_id, dev_out.files)
                    self._emit(
                        resolved_run_id,
                        "files_saved",
                        {
                            "agent": "developer",
                            "iteration": iteration,
                            "message": f"Saved {len(dev_out.files)} source file(s) to workspace.",
                        },
                    )
                result.developer = dev_out
                self._wait_if_paused(result)

                qa_out = self._execute_step(
                    result,
                    "qa",
                    QAInput(
                        run_id=resolved_run_id,
                        generated_files=dev_out.files,
                        requirements=req_out.requirements,
                        user_stories=req_out.user_stories,
                        openapi_yaml=arch_out.openapi_yaml,
                        iteration=iteration,
                    ),
                    iteration=iteration,
                )  # type: ignore[assignment]
                self.artifact_store.save_workspace_files(resolved_run_id, qa_out.test_files)
                self._wait_if_paused(result)

                # On hosts without Docker (e.g. Render), allow skipping sandbox execution safely
                # without running untrusted generated code on the host or claiming tests passed.
                if not self.settings.sandbox_enabled and self.settings.sandbox_allow_skip:
                    sandbox_skipped = True
                    report = QAReport(
                        passed=False,
                        total_tests=len(qa_out.test_cases),
                        passed_count=0,
                        failed_count=0,
                        coverage_pct=0.0,
                        logs=(
                            "Docker sandbox is disabled on this host "
                            "(SANDBOX_ENABLED=false, SANDBOX_ALLOW_SKIP=true). "
                            "Generated tests were saved but NOT executed."
                        ),
                        failures=[],
                    )
                    qa_out.report = report
                    result.qa = qa_out
                    self.artifact_store.save_json(
                        resolved_run_id, f"04_qa_iter{iteration}.json", qa_out.model_dump()
                    )
                    self._commit_graph_items(
                        resolved_run_id,
                        list(dev_out.graph_nodes),
                        list(dev_out.graph_edges),
                        result.graph_commits,
                    )
                    for src_file in [*dev_out.files, *qa_out.test_files]:
                        self._index_rag_artifact(
                            resolved_run_id, "code", src_file.path, src_file.content
                        )
                    self._emit(
                        resolved_run_id,
                        "sandbox_skipped",
                        {
                            "agent": "qa",
                            "iteration": iteration,
                            "message": (
                                "Sandbox disabled on this host — skipped pytest execution "
                                "and continuing to DevOps & Docs."
                            ),
                        },
                    )
                    break

                self._emit(
                    resolved_run_id,
                    "sandbox_started",
                    {
                        "agent": "qa",
                        "iteration": iteration,
                        "message": f"Executing {len(qa_out.test_files)} test file(s) in Docker sandbox...",
                    },
                )

                # Authoritative test execution inside isolated Docker sandbox.
                sandbox_res = self._get_sandbox().run_pytest(
                    dev_out.files,
                    test_files=qa_out.test_files,
                    workspace_dir=ws_dir,
                )
                report = self._get_sandbox().to_qa_report(sandbox_res)
                qa_out.report = report
                result.qa = qa_out
                self.artifact_store.save_json(
                    resolved_run_id, f"04_qa_iter{iteration}.json", qa_out.model_dump()
                )

                if report.passed:
                    result.passed = True
                    # Commit verified developer nodes/edges + TestCase-[:VERIFIES]->Requirement edges.
                    tc_nodes: list[GraphNodeSpec] = []
                    verifies_edges = list(qa_out.verifies_edges)
                    for tc in qa_out.test_cases:
                        tc.status = "passed"
                        tc_nodes.append(
                            GraphNodeSpec(
                                id=tc.id,
                                label=NodeLabel.TEST_CASE,
                                properties={
                                    "name": tc.name,
                                    "file_path": tc.file_path,
                                    "status": "passed",
                                },
                            )
                        )
                        for req_id in tc.requirement_ids:
                            verifies_edges.append(
                                GraphEdgeSpec(
                                    source_label=NodeLabel.TEST_CASE,
                                    source_id=tc.id,
                                    type=RelationshipType.VERIFIES,
                                    target_label=NodeLabel.REQUIREMENT,
                                    target_id=req_id,
                                    properties={"iteration": iteration},
                                )
                            )
                    self._commit_graph_items(
                        resolved_run_id,
                        [*dev_out.graph_nodes, *tc_nodes],
                        [*dev_out.graph_edges, *verifies_edges],
                        result.graph_commits,
                    )
                    for src_file in [*dev_out.files, *qa_out.test_files]:
                        self._index_rag_artifact(resolved_run_id, "code", src_file.path, src_file.content)

                    self._emit(
                        resolved_run_id,
                        "qa_passed",
                        {"iteration": iteration, "coverage_pct": report.coverage_pct},
                    )
                    break

                # Infra/sandbox errors cannot be fixed by retrying Developer code generation.
                infra_error = bool(report.failures) and all(
                    f.error_type in {"DockerException", "ConfigurationError"}
                    or f.test_name in {"docker_sandbox_error", "sandbox_disabled"}
                    for f in report.failures
                )
                self._emit(
                    resolved_run_id,
                    "qa_failed",
                    {
                        "iteration": iteration,
                        "failed_count": report.failed_count,
                        "failures": [f.model_dump() for f in report.failures],
                        "message": (
                            f"Sandbox error: {report.failures[0].message}"
                            if infra_error and report.failures
                            else ""
                        ),
                    },
                )
                if infra_error:
                    result.status = "error"
                    result.error = report.failures[0].message if report.failures else report.logs
                    break

                # Failed QA -> send structured breakdown back to Developer on next iteration.
                qa_feedback = report

            # --- Stage 5: DevOps & Docs Agent (only when QA passes) ---
            all_files: list[GeneratedFile] = []
            if arch_out.openapi_yaml:
                all_files.append(GeneratedFile(path="openapi.yaml", content=arch_out.openapi_yaml, language="yaml"))
            if dev_out is not None:
                all_files.extend(dev_out.files)
            if qa_out is not None:
                all_files.extend(qa_out.test_files)

            if result.status == "error":
                pass
            elif (result.passed or sandbox_skipped) and dev_out is not None and qa_out is not None:
                devops_out: DevOpsDocsOutput = self._execute_step(
                    result,
                    "devops_docs",
                    DevOpsDocsInput(
                        run_id=resolved_run_id,
                        project_name=project_name,
                        verified_files=dev_out.files,
                        test_report=qa_out.report,
                        openapi_yaml=arch_out.openapi_yaml,
                        graph_context=graph_ctx,
                    ),
                )  # type: ignore[assignment]
                result.devops_docs = devops_out
                self.artifact_store.save_json(
                    resolved_run_id, "05_devops_docs.json", devops_out.model_dump()
                )
                doc_files = devops_out.to_generated_files()
                self.artifact_store.save_workspace_files(resolved_run_id, doc_files)
                all_files.extend(doc_files)

                doc_nodes = [
                    GraphNodeSpec(
                        id=f"DOC-{resolved_run_id}-{idx}",
                        label=NodeLabel.DOCUMENT,
                        properties={"title": f.path, "path": f.path},
                    )
                    for idx, f in enumerate(doc_files, start=1)
                ]
                doc_edges: list[GraphEdgeSpec] = []
                for req in req_out.requirements:
                    for dn in doc_nodes[:2]:
                        doc_edges.append(
                            GraphEdgeSpec(
                                source_label=NodeLabel.REQUIREMENT,
                                source_id=req.id,
                                type=RelationshipType.DOCUMENTED_BY,
                                target_label=NodeLabel.DOCUMENT,
                                target_id=dn.id,
                            )
                        )
                self._commit_graph_items(resolved_run_id, doc_nodes, doc_edges, result.graph_commits)
                for df in doc_files:
                    self._index_rag_artifact(resolved_run_id, "doc", df.path, df.content)

                result.status = "completed"
            else:
                result.status = "failed_qa"

            result.generated_files = all_files
        except RunCancelledError:
            result.status = "stopped"
            result.error = "Stopped by user."
            self._emit(
                resolved_run_id,
                "run_stopped",
                {"message": "Run stopped by user. You can Resume from the last checkpoint or Rebuild."},
            )
        except Exception as exc:
            logger.exception("Workflow run %s failed unexpectedly", resolved_run_id)
            result.status = "error"
            result.error = str(exc)
        finally:
            result.finished_at = _utc_now()
            result.duration_seconds = round(
                (initial_duration_seconds if resume else 0.0) + (time.monotonic() - overall_start),
                3,
            )

            final_report = result.qa.report if result.qa else None
            pass_rate = (
                round((final_report.passed_count / final_report.total_tests) * 100.0, 2)
                if final_report and final_report.total_tests > 0
                else 0.0
            )
            result.metrics = {
                "test_pass_rate": pass_rate,
                "iterations_to_pass": result.iterations if result.passed else None,
                "total_iterations": result.iterations,
                "coverage_pct": final_report.coverage_pct if final_report else 0.0,
                "traceability_coverage_pct": self._safe_traceability_coverage(resolved_run_id),
                "duration_seconds": result.duration_seconds,
                "generated_file_count": len(result.generated_files),
                "sandbox_skipped": sandbox_skipped,
            }
            self._persist_state(result)
            self._emit(
                resolved_run_id,
                "run_finished",
                {"status": result.status, "passed": result.passed, "metrics": result.metrics},
            )

        return result


__all__ = [
    "AgentStepStatus",
    "RunCancelledError",
    "RunStatus",
    "SoftwareEngineeringOrchestrator",
    "WorkflowResult",
    "build_agent_tools",
]
