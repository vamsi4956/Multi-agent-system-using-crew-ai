"""Evaluation metrics aggregation and benchmark runner for the multi-agent platform."""

from __future__ import annotations

import json
import tempfile
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from agents.schemas import (
    APIEndpointSpec,
    ArchitectOutput,
    DatabaseField,
    DatabaseModelSpec,
    DeveloperOutput,
    DevOpsDocsOutput,
    FunctionSignature,
    GeneratedFile,
    GherkinScenario,
    GraphEdgeSpec,
    GraphNodeSpec,
    QAFailureItem,
    QAOutput,
    QAReport,
    RequirementNodeSpec,
    RequirementsOutput,
    ServiceSpec,
    TestCaseSpec,
    UserStorySpec,
)
from app.config import Settings
from crew.artifacts import RunArtifactStore
from crew.orchestrator import SoftwareEngineeringOrchestrator
from graph.schema import NodeLabel, RelationshipType, Subgraph
from sandbox.runner import DockerSandboxRunner, SandboxResult

DEMO_SCENARIOS: list[dict[str, Any]] = [
    {
        "project_name": "ecommerce-checkout",
        "prompt": (
            "Build an e-commerce checkout system that accepts card and UPI payments, "
            "deducts inventory, and emails an invoice."
        ),
        "simulate_fail_first": True,
    },
    {
        "project_name": "order-tracking-api",
        "prompt": (
            "Create an order tracking API that shows live fulfillment status and "
            "notifies customers on delivery milestones."
        ),
        "simulate_fail_first": False,
    },
    {
        "project_name": "inventory-restock-webhook",
        "prompt": (
            "Build an inventory threshold service that triggers a signed webhook when "
            "SKU stock drops below reorder level."
        ),
        "simulate_fail_first": False,
    },
]


class RunEvaluationRecord(BaseModel):
    """Normalized evaluation metrics for a single pipeline run."""

    run_id: str
    project_name: str
    status: str
    passed: bool
    test_pass_rate: float = 0.0
    iterations_to_pass: int | None = None
    total_iterations: int = 0
    traceability_coverage_pct: float = 0.0
    code_coverage_pct: float = 0.0
    duration_seconds: float = 0.0


class EvaluationSummary(BaseModel):
    """Aggregate evaluation metrics across one or more pipeline runs."""

    generated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    mode: str = "stored"
    total_runs: int = 0
    completed_runs: int = 0
    run_success_rate_pct: float = 0.0
    avg_test_pass_rate_pct: float = 0.0
    avg_iterations_to_pass: float = 0.0
    avg_traceability_coverage_pct: float = 0.0
    avg_code_coverage_pct: float = 0.0
    avg_time_per_run_seconds: float = 0.0
    min_time_seconds: float = 0.0
    max_time_seconds: float = 0.0
    runs: list[RunEvaluationRecord] = Field(default_factory=list)


def _mean(values: Sequence[float]) -> float:
    return round(sum(values) / len(values), 2) if values else 0.0


def compute_evaluation_summary(
    run_metadatas: Sequence[dict[str, Any]],
    *,
    mode: str = "stored",
) -> EvaluationSummary:
    """Aggregate the four core platform evaluation metrics from run metadata dicts."""
    records: list[RunEvaluationRecord] = []
    for meta in run_metadatas:
        metrics = dict(meta.get("metrics") or {})
        passed = bool(meta.get("passed", False))
        total_iter = int(metrics.get("total_iterations", meta.get("iterations", 0)) or 0)
        raw_iter_to_pass = metrics.get("iterations_to_pass")
        iter_to_pass = (
            int(raw_iter_to_pass)
            if raw_iter_to_pass is not None
            else (total_iter if passed else None)
        )
        records.append(
            RunEvaluationRecord(
                run_id=str(meta.get("run_id", "")),
                project_name=str(meta.get("project_name", "unknown")),
                status=str(meta.get("status", "unknown")),
                passed=passed,
                test_pass_rate=float(metrics.get("test_pass_rate", 0.0) or 0.0),
                iterations_to_pass=iter_to_pass,
                total_iterations=total_iter,
                traceability_coverage_pct=float(metrics.get("traceability_coverage_pct", 0.0) or 0.0),
                code_coverage_pct=float(metrics.get("coverage_pct", 0.0) or 0.0),
                duration_seconds=float(
                    metrics.get("duration_seconds", meta.get("duration_seconds", 0.0)) or 0.0
                ),
            )
        )

    if not records:
        return EvaluationSummary(mode=mode)

    completed = [r for r in records if r.passed]
    passing_iters = [float(r.iterations_to_pass) for r in completed if r.iterations_to_pass is not None]
    durations = [r.duration_seconds for r in records]

    return EvaluationSummary(
        mode=mode,
        total_runs=len(records),
        completed_runs=len(completed),
        run_success_rate_pct=round((len(completed) / len(records)) * 100.0, 2),
        avg_test_pass_rate_pct=_mean([r.test_pass_rate for r in records]),
        avg_iterations_to_pass=_mean(passing_iters),
        avg_traceability_coverage_pct=_mean([r.traceability_coverage_pct for r in records]),
        avg_code_coverage_pct=_mean([r.code_coverage_pct for r in records]),
        avg_time_per_run_seconds=_mean(durations),
        min_time_seconds=round(min(durations), 3),
        max_time_seconds=round(max(durations), 3),
        runs=records,
    )


def evaluate_stored_runs(runs_dir: Path | str | None = None) -> EvaluationSummary:
    """Compute evaluation metrics from all run metadata files in ``runs_dir``."""
    store = RunArtifactStore(runs_dir)
    return compute_evaluation_summary(store.list_runs(), mode="stored")


# --- In-memory doubles for deterministic simulated benchmarking ---


class _EvalKG:
    def __init__(self) -> None:
        self.nodes: dict[str, str] = {}
        self.verifies: set[tuple[str, str]] = set()

    def get_context_for_keywords(self, keywords: list[str], limit: int = 20) -> Subgraph:
        return Subgraph()

    def get_architecture_snapshot(self, limit: int = 50) -> list[dict[str, Any]]:
        return []

    def find_reusable_functions(self, keywords: list[str] | None = None, limit: int = 40):
        return []

    def upsert_node(self, label: Any, node_id: str, properties: dict[str, Any]) -> None:
        self.nodes[node_id] = str(label)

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
        if rel_type == RelationshipType.VERIFIES:
            self.verifies.add((source_id, target_id))

    def get_traceability_coverage(self, run_id: str | None = None) -> dict[str, Any]:
        req_ids = {nid for nid, lbl in self.nodes.items() if lbl == "Requirement"}
        verified = {dst for _src, dst in self.verifies if dst in req_ids}
        pct = round((len(verified) / len(req_ids)) * 100.0, 2) if req_ids else 0.0
        return {"total_requirements": len(req_ids), "verified_requirements": len(verified), "coverage_pct": pct}


class _EvalRAG:
    def retrieve(self, query: str, n_results: int = 5):
        return []

    def format_context(self, chunks) -> str:
        return ""

    def index_artifact(self, *_args, **_kwargs) -> int:
        return 1


class _EvalSandbox:
    def __init__(self, fail_first: bool) -> None:
        self.fail_first = fail_first
        self.calls = 0

    def run_pytest(self, files, test_files=(), workspace_dir=None) -> SandboxResult:
        self.calls += 1
        if self.fail_first and self.calls == 1:
            return SandboxResult(
                exit_code=1,
                passed=False,
                total_tests=4,
                passed_count=3,
                failed_count=1,
                coverage_pct=78.5,
                failures=[
                    QAFailureItem(
                        test_name="test_upi_payment_deducts_inventory",
                        file_path="tests/test_service.py",
                        message="UPI payment did not trigger atomic inventory deduction.",
                        suggested_fix="Call deduct_inventory() inside the UPI branch before emailing invoice.",
                    )
                ],
            )
        return SandboxResult(
            exit_code=0,
            passed=True,
            total_tests=4,
            passed_count=4,
            failed_count=0,
            coverage_pct=93.0,
        )

    @staticmethod
    def to_qa_report(result: SandboxResult) -> QAReport:
        return DockerSandboxRunner.to_qa_report(result)


def _simulated_step_runner(project_name: str):
    prefix = project_name.upper().replace("-", "_")[:12]
    req = RequirementNodeSpec(
        id=f"REQ-{prefix}-001",
        title=f"Core flow for {project_name}",
        description=f"Implement primary business logic and API for {project_name}.",
        priority="high",
        acceptance_criteria=["Valid input succeeds", "Invalid input rejected cleanly"],
    )
    story = UserStorySpec(
        id=f"US-{prefix}-001",
        requirement_id=req.id,
        title=f"Primary user journey for {project_name}",
        as_a="user",
        i_want=f"to use {project_name}",
        so_that="the workflow completes reliably",
        gherkin_scenarios=[
            GherkinScenario(
                title="Happy path",
                given="valid request data",
                when="the endpoint is called",
                then="it returns HTTP 201 and persists state",
            )
        ],
    )
    arch = ArchitectOutput(
        architecture_summary=f"FastAPI architecture for {project_name}",
        openapi_yaml=f"openapi: 3.1.0\ninfo:\n  title: {project_name}\n  version: 1.0.0\n",
        services=[ServiceSpec(id=f"SVC-{prefix}", name=f"{project_name}_service")],
        endpoints=[
            APIEndpointSpec(
                id=f"EP-{prefix}-POST",
                service_id=f"SVC-{prefix}",
                method="POST",
                path=f"/api/v1/{project_name}",
                summary=f"Execute {project_name}",
            )
        ],
        database_models=[
            DatabaseModelSpec(
                id=f"DBM-{prefix}",
                name="Record",
                table_name="records",
                fields=[DatabaseField(name="id", field_type="UUID", constraints="PRIMARY KEY")],
            )
        ],
        function_signatures=[
            FunctionSignature(
                id=f"FN-{prefix}",
                name="execute_flow",
                file_path="app/service.py",
                signature="def execute_flow(payload: dict) -> dict",
            )
        ],
        nodes=[GraphNodeSpec(id=f"SVC-{prefix}", label=NodeLabel.SERVICE, properties={"name": project_name})],
        edges=[
            GraphEdgeSpec(
                source_label=NodeLabel.REQUIREMENT,
                source_id=req.id,
                type=RelationshipType.IMPLEMENTED_BY,
                target_label=NodeLabel.SERVICE,
                target_id=f"SVC-{prefix}",
            )
        ],
    )

    def _run(agent_key: str, _payload: Any, iteration: int):
        if agent_key == "requirements":
            return RequirementsOutput(
                feature_summary=f"Requirements for {project_name}",
                requirements=[req],
                user_stories=[story],
            )
        if agent_key == "architect":
            return arch
        if agent_key == "developer":
            return DeveloperOutput(
                summary=f"Generated {project_name} implementation (iter {iteration})",
                files=[
                    GeneratedFile(
                        path="app/service.py",
                        content=f"# {project_name} iteration {iteration}\ndef execute_flow(payload: dict) -> dict:\n    return {{'ok': True, 'data': payload}}\n",
                        language="python",
                    )
                ],
            )
        if agent_key == "qa":
            return QAOutput(
                summary=f"Generated pytest suite (iter {iteration})",
                test_files=[
                    GeneratedFile(
                        path="tests/test_service.py",
                        content="from app.service import execute_flow\n\ndef test_flow():\n    assert execute_flow({'a': 1})['ok'] is True\n",
                        language="python",
                    )
                ],
                test_cases=[
                    TestCaseSpec(
                        id=f"TC-{prefix}-001",
                        name="test_flow",
                        file_path="tests/test_service.py",
                        requirement_ids=[req.id],
                    )
                ],
                report=QAReport(passed=False),
            )
        return DevOpsDocsOutput(
            summary=f"Release artifacts for {project_name}",
            readme_md=f"# {project_name}",
            api_md=f"# {project_name} API",
            swagger_html="<html><body>Swagger UI</body></html>",
            dockerfile="FROM python:3.11-slim",
            docker_compose_yml="services: {}",
            github_actions_yml="name: CI",
        )

    return _run


def run_benchmark_suite(
    *,
    mode: str = "simulated",
    output_dir: Path | str | None = None,
    scenarios: Sequence[dict[str, Any]] | None = None,
) -> EvaluationSummary:
    """Execute benchmark scenarios and return aggregated evaluation metrics."""
    selected = list(scenarios or DEMO_SCENARIOS)
    if mode == "stored":
        return evaluate_stored_runs(output_dir)

    if mode not in {"simulated", "live"}:
        raise ValueError(f"Unsupported evaluation mode '{mode}'. Use 'simulated', 'live', or 'stored'.")

    metadatas: list[dict[str, Any]] = []
    if mode == "simulated":
        with tempfile.TemporaryDirectory(prefix="mas_eval_") as tmp:
            root = Path(output_dir).resolve() if output_dir else Path(tmp)
            store = RunArtifactStore(root)
            for idx, scenario in enumerate(selected, start=1):
                orchestrator = SoftwareEngineeringOrchestrator(
                    settings=Settings(runs_dir=str(root), max_qa_retries=3),
                    kg=_EvalKG(),
                    rag=_EvalRAG(),
                    sandbox=_EvalSandbox(bool(scenario.get("simulate_fail_first", False))),
                    artifact_store=store,
                    step_runner=_simulated_step_runner(scenario["project_name"]),
                )
                res = orchestrator.run(
                    scenario["prompt"],
                    run_id=f"eval-{idx:02d}-{scenario['project_name']}",
                    project_name=scenario["project_name"],
                )
                store.create_run_zip(res.run_id)
                metadatas.append(res.model_dump())
    else:
        store = RunArtifactStore(output_dir)
        orchestrator = SoftwareEngineeringOrchestrator(artifact_store=store)
        for scenario in selected:
            res = orchestrator.run(
                scenario["prompt"],
                project_name=scenario["project_name"],
            )
            metadatas.append(res.model_dump())

    return compute_evaluation_summary(metadatas, mode=mode)


def format_markdown_report(summary: EvaluationSummary) -> str:
    """Render an evaluation summary as a clean Markdown report."""
    lines = [
        "# Platform Evaluation Report",
        "",
        f"- **Generated At**: `{summary.generated_at}`",
        f"- **Mode**: `{summary.mode}`",
        f"- **Total Runs**: {summary.total_runs} ({summary.completed_runs} passed)",
        "",
        "## Aggregate Metrics",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Run Success Rate | {summary.run_success_rate_pct:.2f}% |",
        f"| Test Pass Rate (avg) | {summary.avg_test_pass_rate_pct:.2f}% |",
        f"| Feedback Iterations to Pass (avg) | {summary.avg_iterations_to_pass:.2f} |",
        f"| Requirement-to-Test Traceability Coverage (avg) | {summary.avg_traceability_coverage_pct:.2f}% |",
        f"| Code Coverage (avg) | {summary.avg_code_coverage_pct:.2f}% |",
        f"| Time per Run (avg / min / max) | {summary.avg_time_per_run_seconds:.3f}s / {summary.min_time_seconds:.3f}s / {summary.max_time_seconds:.3f}s |",
        "",
        "## Per-Run Breakdown",
        "",
        "| Run ID | Project | Status | Test Pass Rate | Iterations | Traceability | Code Cov | Time (s) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in summary.runs:
        iters = str(r.iterations_to_pass) if r.iterations_to_pass is not None else f"{r.total_iterations} (fail)"
        lines.append(
            f"| `{r.run_id}` | {r.project_name} | {r.status} | {r.test_pass_rate:.1f}% | "
            f"{iters} | {r.traceability_coverage_pct:.1f}% | {r.code_coverage_pct:.1f}% | "
            f"{r.duration_seconds:.3f} |"
        )
    return "\n".join(lines) + "\n"


def save_evaluation_report(summary: EvaluationSummary, output_dir: Path | str) -> tuple[Path, Path]:
    """Write JSON and Markdown evaluation reports to ``output_dir``."""
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / "evaluation_report.json"
    md_path = out / "evaluation_report.md"
    json_path.write_text(json.dumps(summary.model_dump(), indent=2), encoding="utf-8")
    md_path.write_text(format_markdown_report(summary), encoding="utf-8")
    return json_path, md_path
