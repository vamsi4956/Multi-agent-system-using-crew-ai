"""Unit tests verifying Phase 3 agent schemas, LLM config, tools, and definitions."""

from __future__ import annotations

import json
from typing import Any

import pytest

from agents import (
    AGENT_SCHEMAS,
    APIEndpointSpec,
    ArchitectInput,
    ArchitectOutput,
    DatabaseField,
    DatabaseModelSpec,
    DeveloperInput,
    DeveloperOutput,
    DevOpsDocsInput,
    DevOpsDocsOutput,
    FunctionSignature,
    GeneratedFile,
    GherkinScenario,
    GraphEdgeSpec,
    GraphNodeSpec,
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
    build_agent_tools,
    build_llm_kwargs,
    create_all_agents,
    list_agent_metadata,
)
from app.config import Settings
from graph.schema import GraphNode, ImpactAnalysisResult, NodeLabel, RelationshipType, Subgraph
from rag.service import RetrievedChunk


class _FakeKG:
    def get_context_for_keywords(self, keywords: list[str], limit: int = 20) -> Subgraph:
        return Subgraph(
            nodes=[
                GraphNode(
                    id="REQ-CHECKOUT-001",
                    label=NodeLabel.REQUIREMENT,
                    properties={"title": f"Matched {keywords[0]}"},
                )
            ]
        )

    def find_reusable_functions(
        self, keywords: list[str] | None = None, limit: int = 30
    ) -> list[dict[str, Any]]:
        return [
            {
                "id": "FN-CHARGE",
                "name": "charge_payment",
                "signature": "def charge_payment(method: str, amount: float) -> dict",
                "file_path": "services/payment.py",
            }
        ]

    def get_architecture_snapshot(self, limit: int = 100) -> list[dict[str, Any]]:
        return [{"service": {"id": "SVC-CHECKOUT", "name": "CheckoutService"}, "endpoints": []}]

    def analyze_impact(self, node_id: str, max_depth: int = 6) -> ImpactAnalysisResult:
        return ImpactAnalysisResult(
            root_id=node_id,
            root_label="Requirement",
            max_depth=max_depth,
            total_impacted=2,
            regeneration_plan=["Update endpoint", "Re-run tests"],
        )

    def close(self) -> None:
        return None


class _FakeRAG:
    def retrieve(self, query: str, collection_key=None, n_results: int = 5):
        return [
            RetrievedChunk(
                chunk_id="chk-1",
                collection=collection_key or "requirements",
                text=f"Relevant context for: {query}",
                metadata={"source": "specs/checkout.md", "doc_type": "requirement"},
                distance=0.1,
                score=0.91,
            )
        ]

    def format_context(self, chunks, max_chars: int = 4000) -> str:
        return "\n".join(f"[{c.metadata['source']}] {c.text}" for c in chunks)


# --- Schema Tests ---


def test_all_five_agent_schema_pairs_registered() -> None:
    assert set(AGENT_SCHEMAS.keys()) == {
        "requirements",
        "architect",
        "developer",
        "qa",
        "devops_docs",
    }
    meta = list_agent_metadata()
    assert len(meta) == 5
    assert all(m["role"] and m["input_schema"] and m["output_schema"] for m in meta)


def test_end_to_end_checkout_pydantic_schemas() -> None:
    req = RequirementNodeSpec(
        id="REQ-CHECKOUT-001",
        title="Card and UPI Checkout",
        description="Accept card and UPI payments, deduct inventory, email invoice.",
        priority="high",
        acceptance_criteria=["Supports card and UPI", "Deducts inventory atomically"],
    )
    story = UserStorySpec(
        id="US-CHECKOUT-001",
        requirement_id=req.id,
        title="Pay with card or UPI",
        as_a="customer",
        i_want="to pay with card or UPI",
        so_that="I can complete my order and get an invoice",
        priority="high",
        acceptance_criteria=req.acceptance_criteria,
        gherkin_scenarios=[
            GherkinScenario(
                title="UPI success",
                given="a cart with 1 in-stock item",
                when="the customer submits a valid UPI payment",
                then="inventory drops by 1 and an invoice email is queued",
            )
        ],
    )

    req_in = RequirementsInput(run_id="run-1", user_prompt="Build checkout")
    req_out = RequirementsOutput(
        feature_summary="E-commerce checkout with card/UPI",
        requirements=[req],
        user_stories=[story],
        requirement_nodes=[
            GraphNodeSpec(id=req.id, label=NodeLabel.REQUIREMENT, properties={"title": req.title})
        ],
        edges=[
            GraphEdgeSpec(
                source_label=NodeLabel.USER_STORY,
                source_id=story.id,
                type=RelationshipType.DERIVED_FROM,
                target_label=NodeLabel.REQUIREMENT,
                target_id=req.id,
            )
        ],
    )
    assert req_in.run_id == "run-1"
    assert req_out.user_stories[0].gherkin_scenarios[0].title == "UPI success"

    arch_in = ArchitectInput(run_id="run-1", requirements=[req], user_stories=[story])
    arch_out = ArchitectOutput(
        architecture_summary="FastAPI Checkout Service",
        openapi_yaml="openapi: 3.1.0\ninfo:\n  title: Checkout API\n  version: 1.0.0\n",
        services=[ServiceSpec(id="SVC-CHECKOUT", name="CheckoutService")],
        endpoints=[
            APIEndpointSpec(
                id="EP-POST-CHECKOUT",
                service_id="SVC-CHECKOUT",
                method="POST",
                path="/api/v1/checkout",
                summary="Execute checkout",
                function_id="FN-CHECKOUT",
            )
        ],
        database_models=[
            DatabaseModelSpec(
                id="DBM-ORDER",
                name="Order",
                table_name="orders",
                fields=[DatabaseField(name="id", field_type="UUID", constraints="PRIMARY KEY")],
            )
        ],
        function_signatures=[
            FunctionSignature(
                id="FN-CHECKOUT",
                name="process_checkout",
                file_path="app/checkout.py",
                signature="def process_checkout(req: CheckoutRequest) -> CheckoutResponse",
            )
        ],
    )
    assert arch_in.requirements[0].id == req.id

    qa_report = QAReport(
        passed=False,
        total_tests=2,
        passed_count=1,
        failed_count=1,
        coverage_pct=82.5,
        logs="1 failed",
        failures=[
            QAFailureItem(
                test_name="test_upi_payment",
                file_path="tests/test_checkout.py",
                message="Expected 201, got 400",
                suggested_fix="Allow 'upi' in payment_method validator.",
            )
        ],
    )

    dev_in = DeveloperInput(run_id="run-1", architecture=arch_out, qa_feedback=qa_report, iteration=2)
    dev_out = DeveloperOutput(
        summary="Implemented checkout service",
        files=[GeneratedFile(path="app/checkout.py", content="def process_checkout(): pass", language="python")],
        reused_functions=["charge_payment"],
    )
    assert dev_in.iteration == 2

    qa_in = QAInput(run_id="run-1", generated_files=dev_out.files, requirements=[req], user_stories=[story])
    qa_out = QAOutput(
        summary="All tests pass",
        test_files=[GeneratedFile(path="tests/test_checkout.py", content="def test_ok(): assert True", language="python")],
        test_cases=[
            TestCaseSpec(
                id="TC-1",
                name="test_ok",
                file_path="tests/test_checkout.py",
                requirement_ids=[req.id],
                status="passed",
            )
        ],
        report=QAReport(passed=True, total_tests=1, passed_count=1, failed_count=0, coverage_pct=95.0),
        verifies_edges=[
            GraphEdgeSpec(
                source_label=NodeLabel.TEST_CASE,
                source_id="TC-1",
                type=RelationshipType.VERIFIES,
                target_label=NodeLabel.REQUIREMENT,
                target_id=req.id,
            )
        ],
    )
    assert qa_in.generated_files[0].path == "app/checkout.py"
    assert qa_out.report.passed is True

    devops_in = DevOpsDocsInput(
        run_id="run-1",
        project_name="checkout-service",
        verified_files=dev_out.files,
        test_report=qa_out.report,
        openapi_yaml=arch_out.openapi_yaml,
    )
    devops_out = DevOpsDocsOutput(
        summary="Release bundle ready",
        readme_md="# Checkout Service",
        api_md="# API Docs",
        swagger_html="<html><body>Swagger</body></html>",
        dockerfile="FROM python:3.11-slim",
        docker_compose_yml="services: {}",
        github_actions_yml="name: CI",
    )
    assert devops_in.project_name == "checkout-service"
    paths = [f.path for f in devops_out.to_generated_files()]
    assert paths == [
        "README.md",
        "docs/API.md",
        "docs/swagger.html",
        "Dockerfile",
        "docker-compose.yml",
        ".github/workflows/ci.yml",
    ]


# --- LLM Builder Tests ---


def test_build_llm_kwargs_for_all_providers() -> None:
    gemini_kw = build_llm_kwargs(
        Settings(llm_provider="gemini", gemini_api_key="gem-test", llm_temperature=0.2)
    )
    assert gemini_kw["model"] == "gemini/gemini-3.5-flash-lite"
    assert gemini_kw["api_key"] == "gem-test"
    assert gemini_kw["temperature"] == 0.2

    groq_kw = build_llm_kwargs(
        Settings(llm_provider="groq", groq_api_key="gsk-test")
    )
    assert groq_kw["model"] == "groq/llama-3.3-70b-versatile"
    assert groq_kw["api_key"] == "gsk-test"

    ollama_kw = build_llm_kwargs(
        Settings(llm_provider="ollama", llm_model="llama3.1:8b", ollama_base_url="http://ollama:11434")
    )
    assert ollama_kw["model"] == "ollama/llama3.1:8b"
    assert ollama_kw["base_url"] == "http://ollama:11434"
    assert "api_key" not in ollama_kw


def test_ensure_ends_with_user_turn() -> None:
    from agents.llm import ensure_ends_with_user_turn

    # Already ends with user turn -> unchanged
    msgs_ok = [{"role": "user", "content": "hi"}]
    assert ensure_ends_with_user_turn(msgs_ok) == msgs_ok

    # Ends with plain assistant/model turn -> appends user continuation
    msgs_model = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "thinking..."}]
    fixed = ensure_ends_with_user_turn(msgs_model)
    assert len(fixed) == 3
    assert fixed[-1]["role"] == "user"
    assert len(msgs_model) == 2  # does not mutate input

    # Ends with assistant tool call -> untouched
    msgs_tc = [{"role": "assistant", "content": None, "tool_calls": [{"id": "1"}]}]
    assert ensure_ends_with_user_turn(msgs_tc) == msgs_tc


# --- Tool Tests ---


def test_all_agent_tools_execute_cleanly() -> None:
    tools_map = build_agent_tools(kg=_FakeKG(), rag=_FakeRAG())
    assert set(tools_map.keys()) == {
        "requirements",
        "architect",
        "developer",
        "qa",
        "devops_docs",
    }

    # Verify Developer agent receives graph_reusable_functions tool.
    dev_tool_names = [t.name for t in tools_map["developer"]]
    assert "graph_reusable_functions" in dev_tool_names

    # Invoke each unique tool directly.
    by_name = {t.name: t for tools in tools_map.values() for t in tools}

    ctx = json.loads(by_name["graph_context_lookup"]._run(keywords=["checkout"]))
    assert ctx["nodes"][0]["id"] == "REQ-CHECKOUT-001"

    reusable = json.loads(by_name["graph_reusable_functions"]._run(keywords=["charge"]))
    assert reusable[0]["name"] == "charge_payment"

    arch = json.loads(by_name["graph_architecture_snapshot"]._run())
    assert arch[0]["service"]["id"] == "SVC-CHECKOUT"

    schema = json.loads(by_name["graph_schema_inspector"]._run())
    assert "Requirement" in schema["nodes"]

    impact = json.loads(by_name["graph_impact_analysis"]._run(node_id="REQ-CHECKOUT-001"))
    assert impact["total_impacted"] == 2

    rag_out = by_name["rag_semantic_search"]._run(query="UPI payment", collection="requirements")
    assert "specs/checkout.md" in rag_out


# --- Agent Factory Test ---


def test_create_all_agents_builds_five_crewai_agents() -> None:
    from crewai import LLM

    dummy_llm = LLM(model="gemini/gemini-3.5-flash-lite", api_key="dummy-not-called")
    agents = create_all_agents(
        settings=Settings(crew_verbose=False),
        kg=_FakeKG(),
        rag=_FakeRAG(),
        llm=dummy_llm,
    )
    assert set(agents.keys()) == {
        "requirements",
        "architect",
        "developer",
        "qa",
        "devops_docs",
    }
    for agent in agents.values():
        assert agent.role
        assert agent.goal
        assert agent.backstory
        assert len(agent.tools) >= 3
        assert agent.allow_delegation is False
