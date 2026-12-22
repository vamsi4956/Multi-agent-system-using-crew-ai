"""Platform-wide tests and evaluation metric tests for Phase 7."""

from __future__ import annotations

from pathlib import Path

from app.evaluation import (
    compute_evaluation_summary,
    format_markdown_report,
    run_benchmark_suite,
    save_evaluation_report,
)


def test_compute_evaluation_summary_empty() -> None:
    summary = compute_evaluation_summary([])
    assert summary.total_runs == 0
    assert summary.run_success_rate_pct == 0.0
    assert summary.avg_iterations_to_pass == 0.0


def test_compute_evaluation_summary_mixed_runs() -> None:
    runs = [
        {
            "run_id": "r1",
            "project_name": "checkout",
            "status": "completed",
            "passed": True,
            "iterations": 2,
            "duration_seconds": 12.0,
            "metrics": {
                "test_pass_rate": 100.0,
                "iterations_to_pass": 2,
                "total_iterations": 2,
                "traceability_coverage_pct": 100.0,
                "coverage_pct": 94.0,
                "duration_seconds": 12.0,
            },
        },
        {
            "run_id": "r2",
            "project_name": "billing",
            "status": "failed_qa",
            "passed": False,
            "iterations": 3,
            "duration_seconds": 18.0,
            "metrics": {
                "test_pass_rate": 50.0,
                "iterations_to_pass": None,
                "total_iterations": 3,
                "traceability_coverage_pct": 0.0,
                "coverage_pct": 60.0,
                "duration_seconds": 18.0,
            },
        },
    ]
    summary = compute_evaluation_summary(runs)
    assert summary.total_runs == 2
    assert summary.completed_runs == 1
    assert summary.run_success_rate_pct == 50.0
    assert summary.avg_test_pass_rate_pct == 75.0
    assert summary.avg_iterations_to_pass == 2.0
    assert summary.avg_traceability_coverage_pct == 50.0
    assert summary.avg_time_per_run_seconds == 15.0
    assert summary.min_time_seconds == 12.0
    assert summary.max_time_seconds == 18.0


def test_simulated_benchmark_suite_and_report_export(tmp_path: Path) -> None:
    summary = run_benchmark_suite(mode="simulated")
    assert summary.total_runs == 3
    assert summary.completed_runs == 3
    assert summary.run_success_rate_pct == 100.0
    assert summary.avg_test_pass_rate_pct == 100.0
    # Checkout demo fails once then passes on iter 2 -> avg = (2 + 1 + 1) / 3 = 1.33
    assert summary.avg_iterations_to_pass == 1.33
    assert summary.avg_traceability_coverage_pct == 100.0
    assert summary.avg_time_per_run_seconds >= 0.0

    json_path, md_path = save_evaluation_report(summary, tmp_path)
    assert json_path.is_file()
    md = md_path.read_text(encoding="utf-8")
    assert "Test Pass Rate" in md
    assert "Feedback Iterations to Pass" in md
    assert "Requirement-to-Test Traceability Coverage" in md
    assert "Time per Run" in md
    assert "ecommerce-checkout" in md


def test_format_markdown_report_contains_all_rows() -> None:
    summary = compute_evaluation_summary(
        [
            {
                "run_id": "run-demo",
                "project_name": "ecommerce-checkout",
                "status": "completed",
                "passed": True,
                "metrics": {
                    "test_pass_rate": 100.0,
                    "iterations_to_pass": 1,
                    "traceability_coverage_pct": 100.0,
                    "coverage_pct": 95.0,
                    "duration_seconds": 4.2,
                },
            }
        ]
    )
    report = format_markdown_report(summary)
    assert "`run-demo`" in report
    assert "95.0%" in report


def test_all_platform_packages_import_cleanly() -> None:
    import agents
    import api
    import app.main
    import crew
    import graph
    import rag
    import sandbox

    assert hasattr(app.main, "app")
    assert hasattr(graph, "KnowledgeGraphService")
    assert hasattr(rag, "RAGService")
    assert hasattr(agents, "create_all_agents")
    assert hasattr(sandbox, "DockerSandboxRunner")
    assert hasattr(crew, "SoftwareEngineeringOrchestrator")
    assert hasattr(api, "api_router")
