"""CrewAI Task builders binding each agent to its strict Pydantic output schema."""

from __future__ import annotations

import json

from crewai import Agent, Task

from agents.schemas import (
    ArchitectInput,
    ArchitectOutput,
    DeveloperInput,
    DeveloperOutput,
    DevOpsDocsInput,
    DevOpsDocsOutput,
    QAInput,
    QAOutput,
    RequirementsInput,
    RequirementsOutput,
)


def _dump(model: object) -> str:
    if hasattr(model, "model_dump"):
        return json.dumps(model.model_dump(), indent=2, ensure_ascii=False)  # type: ignore[union-attr]
    return json.dumps(model, indent=2, ensure_ascii=False, default=str)


def build_requirements_task(agent: Agent, payload: RequirementsInput) -> Task:
    """Create the Requirements Agent task producing RequirementsOutput."""
    return Task(
        description=(
            f"Run ID: {payload.run_id}\n"
            "Analyze the feature request below using existing knowledge graph and RAG context.\n"
            "First call `graph_context_lookup` and `rag_semantic_search` if needed to stay "
            "consistent with existing naming and requirements.\n\n"
            f"USER REQUEST:\n{payload.user_prompt}\n\n"
            f"EXISTING GRAPH CONTEXT:\n{json.dumps(payload.existing_graph_context, indent=2)}\n\n"
            f"RAG CONTEXT:\n{payload.rag_context or 'None'}\n\n"
            "Produce:\n"
            "1. Unique Requirement nodes (REQ-...) with priority and acceptance criteria.\n"
            "2. Agile User Stories (US-...) with Gherkin Given/When/Then scenarios.\n"
            "3. Graph nodes (Requirement, UserStory) and DERIVED_FROM edges."
        ),
        expected_output=(
            "A valid JSON object matching RequirementsOutput with requirements, user_stories, "
            "assumptions, requirement_nodes, and edges."
        ),
        agent=agent,
        output_pydantic=RequirementsOutput,
    )


def build_architect_task(agent: Agent, payload: ArchitectInput) -> Task:
    """Create the Architect Agent task producing ArchitectOutput."""
    return Task(
        description=(
            f"Run ID: {payload.run_id}\n"
            "Design the complete technical architecture for the approved requirements and user stories.\n"
            "Call `graph_schema_inspector` and `graph_architecture_snapshot` to follow existing "
            "conventions and avoid duplicating services/models.\n\n"
            f"REQUIREMENTS & USER STORIES:\n{_dump({'requirements': [r.model_dump() for r in payload.requirements], 'user_stories': [u.model_dump() for u in payload.user_stories]})}\n\n"
            f"GRAPH SCHEMA:\n{json.dumps(payload.graph_schema, indent=2)}\n\n"
            f"EXISTING ARCHITECTURE:\n{json.dumps(payload.existing_architecture, indent=2)}\n\n"
            f"RAG CONTEXT:\n{payload.rag_context or 'None'}\n\n"
            "Produce OpenAPI YAML/JSON contracts, services, endpoints, database models, SQL schema, "
            "function signatures, parameterized Cypher statements, and graph nodes/edges linking "
            "Requirement -> Service -> APIEndpoint -> Function and DatabaseModel."
        ),
        expected_output=(
            "A valid JSON object matching ArchitectOutput with OpenAPI contracts, services, "
            "endpoints, database_models, function_signatures, db_schema_sql, cypher_statements, "
            "nodes, and edges."
        ),
        agent=agent,
        output_pydantic=ArchitectOutput,
    )


def build_developer_task(agent: Agent, payload: DeveloperInput) -> Task:
    """Create the Developer Agent task producing DeveloperOutput."""
    feedback_section = "None (first implementation pass)."
    if payload.qa_feedback is not None:
        feedback_section = (
            "IMPORTANT — PREVIOUS QA RUN FAILED. Fix every failure below without breaking passing tests:\n"
            f"{_dump(payload.qa_feedback)}"
        )

    return Task(
        description=(
            f"Run ID: {payload.run_id} | Iteration: {payload.iteration}\n"
            f"Target Stack: {payload.target_language} / {payload.target_framework}\n"
            "MANDATORY FIRST STEP: Call `graph_reusable_functions` to inspect existing utilities "
            "and avoid duplicating logic.\n\n"
            f"ARCHITECTURE CONTRACT:\n{_dump(payload.architecture)}\n\n"
            f"RELATED SUBGRAPH:\n{json.dumps(payload.related_subgraph, indent=2)}\n\n"
            f"KNOWN REUSABLE FUNCTIONS:\n{json.dumps(payload.reusable_functions, indent=2)}\n\n"
            f"RAG CONTEXT:\n{payload.rag_context or 'None'}\n\n"
            f"QA FEEDBACK:\n{feedback_section}\n\n"
            "Write complete, runnable, well-typed source files (NO placeholders, NO TODOs, NO stubs). "
            "Include graph nodes (Function, File, Library) and edges (CALLS, IMPORTS, IMPLEMENTED_BY)."
        ),
        expected_output=(
            "A valid JSON object matching DeveloperOutput with summary, files, reused_functions, "
            "graph_nodes, graph_edges, and notes."
        ),
        agent=agent,
        output_pydantic=DeveloperOutput,
    )


def build_qa_task(agent: Agent, payload: QAInput) -> Task:
    """Create the QA Agent task producing executable pytest suites and QAOutput."""
    return Task(
        description=(
            f"Run ID: {payload.run_id} | Iteration: {payload.iteration}\n"
            "Write comprehensive, self-contained, executable pytest suites verifying every "
            "acceptance criterion, user story, and OpenAPI endpoint.\n"
            "Note: Your generated test files will be executed in an isolated offline Docker sandbox "
            "(no external network calls — mock SMTP/payment gateways cleanly).\n\n"
            f"REQUIREMENTS:\n{_dump([r.model_dump() for r in payload.requirements])}\n\n"
            f"USER STORIES:\n{_dump([u.model_dump() for u in payload.user_stories])}\n\n"
            f"OPENAPI CONTRACT:\n{payload.openapi_yaml or 'None'}\n\n"
            f"GENERATED FILES:\n{_dump([f.model_dump() for f in payload.generated_files])}\n\n"
            "Emit test_files (under tests/), traceable test_cases mapped to requirement_ids and "
            "endpoint_ids, an initial report object, and VERIFIES edges (TestCase -> Requirement/APIEndpoint)."
        ),
        expected_output=(
            "A valid JSON object matching QAOutput with summary, test_files, test_cases, "
            "report, and verifies_edges."
        ),
        agent=agent,
        output_pydantic=QAOutput,
    )


def build_devops_docs_task(agent: Agent, payload: DevOpsDocsInput) -> Task:
    """Create the DevOps & Docs Agent task producing release docs and CI/CD files."""
    return Task(
        description=(
            f"Run ID: {payload.run_id} | Project: {payload.project_name}\n"
            "Generate complete, accurate release documentation and deployment configs for the "
            "verified codebase below.\n\n"
            f"VERIFIED TEST REPORT:\n{_dump(payload.test_report)}\n\n"
            f"OPENAPI CONTRACT:\n{payload.openapi_yaml or 'None'}\n\n"
            f"GRAPH CONTEXT:\n{json.dumps(payload.graph_context, indent=2)}\n\n"
            f"VERIFIED SOURCE FILE PATHS:\n{json.dumps([f.path for f in payload.verified_files], indent=2)}\n\n"
            "Deliver full contents for: readme_md, api_md, swagger_html, dockerfile, "
            "docker_compose_yml, and github_actions_yml."
        ),
        expected_output=(
            "A valid JSON object matching DevOpsDocsOutput with summary, readme_md, api_md, "
            "swagger_html, dockerfile, docker_compose_yml, and github_actions_yml."
        ),
        agent=agent,
        output_pydantic=DevOpsDocsOutput,
    )
