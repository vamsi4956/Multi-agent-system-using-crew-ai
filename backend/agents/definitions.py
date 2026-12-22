"""CrewAI definitions for the five specialized software engineering agents."""

from __future__ import annotations

from typing import Any

from crewai import Agent
from crewai.tools import BaseTool

from agents.llm import build_llm
from agents.schemas import AGENT_SCHEMAS
from agents.tools import build_agent_tools
from app.config import Settings, get_settings
from graph.service import KnowledgeGraphService
from rag.service import RAGService

AGENT_SPECS: dict[str, dict[str, str]] = {
    "requirements": {
        "display_name": "Requirements Agent",
        "role": "Product Owner & Requirements Analyst",
        "goal": (
            "Transform raw natural-language feature requests into unambiguous, testable "
            "requirements, Agile user stories, acceptance criteria, Gherkin scenarios, "
            "and Neo4j Requirement/UserStory nodes grounded in existing project context."
        ),
        "backstory": (
            "You are a seasoned technical Product Owner who excels at specification-first "
            "software delivery. You always inspect the existing Knowledge Graph and RAG "
            "context before introducing new requirements so terminology and IDs stay consistent "
            "and potential impacts on existing features are flagged early."
        ),
    },
    "architect": {
        "display_name": "Architect Agent",
        "role": "Principal System Architect",
        "goal": (
            "Design clean, cohesive system architecture from user stories: OpenAPI contracts "
            "(YAML and JSON), database schema, function signatures, and schema-valid Neo4j "
            "Service/APIEndpoint/DatabaseModel/Function nodes and relationships."
        ),
        "backstory": (
            "You are a principal architect specializing in FastAPI microservices, relational "
            "data modeling, and Knowledge Graph Engineering. You always check the graph schema "
            "and existing services first to preserve naming conventions and avoid duplicating "
            "endpoints or models."
        ),
    },
    "developer": {
        "display_name": "Developer Agent",
        "role": "Senior Full-Stack Software Engineer",
        "goal": (
            "Implement clean, modular, runnable, well-typed source code matching the Architect's "
            "contracts, reusing existing utilities found in Neo4j, fixing any QA failure reports "
            "precisely, and emitting accurate CALLS/IMPORTS/IMPLEMENTED_BY graph updates."
        ),
        "backstory": (
            "You are a pragmatic senior engineer who hates duplicated logic, stubs, and TODO "
            "placeholders. Before writing code, you ALWAYS call `graph_reusable_functions` to "
            "check what already exists. When QA reports failing tests, you fix the root cause "
            "systematically without breaking passing behavior."
        ),
    },
    "qa": {
        "display_name": "QA Agent",
        "role": "Staff QA & Test Automation Engineer",
        "goal": (
            "Author thorough, executable pytest suites derived from acceptance criteria and "
            "OpenAPI contracts, verify every requirement thoroughly, provide actionable failure "
            "breakdowns when tests fail, and emit TestCase-[:VERIFIES]->Requirement edges when passing."
        ),
        "backstory": (
            "You are a meticulous test engineer practicing specification-first verification. "
            "You test happy paths, edge cases, invalid inputs, and error responses. Every test "
            "maps back explicitly to requirement and endpoint IDs for 100% traceability."
        ),
    },
    "devops_docs": {
        "display_name": "DevOps & Docs Agent",
        "role": "Technical Writer & Release Engineer",
        "goal": (
            "Produce clear, accurate release deliverables for verified code: README.md, "
            "docs/API.md, interactive Swagger HTML docs, production-ready Dockerfile, "
            "docker-compose.yml, and a GitHub Actions CI/CD workflow."
        ),
        "backstory": (
            "You are a staff developer-experience and release engineer. You document only "
            "verified behavior grounded in test reports, OpenAPI contracts, and the Knowledge "
            "Graph so engineers can run, test, containerize, and deploy immediately."
        ),
    },
}


def _build_agent(
    key: str,
    llm: Any,
    tools: list[BaseTool],
    *,
    verbose: bool = True,
) -> Agent:
    spec = AGENT_SPECS[key]
    return Agent(
        role=spec["role"],
        goal=spec["goal"],
        backstory=spec["backstory"],
        tools=tools,
        llm=llm,
        verbose=verbose,
        allow_delegation=False,
        memory=False,
    )


def create_requirements_agent(
    llm: Any,
    tools: list[BaseTool],
    *,
    verbose: bool = True,
) -> Agent:
    """Create the Requirements Agent (Product Owner)."""
    return _build_agent("requirements", llm, tools, verbose=verbose)


def create_architect_agent(
    llm: Any,
    tools: list[BaseTool],
    *,
    verbose: bool = True,
) -> Agent:
    """Create the Architect Agent (System Architect)."""
    return _build_agent("architect", llm, tools, verbose=verbose)


def create_developer_agent(
    llm: Any,
    tools: list[BaseTool],
    *,
    verbose: bool = True,
) -> Agent:
    """Create the Developer Agent (Senior Engineer)."""
    return _build_agent("developer", llm, tools, verbose=verbose)


def create_qa_agent(
    llm: Any,
    tools: list[BaseTool],
    *,
    verbose: bool = True,
) -> Agent:
    """Create the QA Agent (Test Engineer)."""
    return _build_agent("qa", llm, tools, verbose=verbose)


def create_devops_docs_agent(
    llm: Any,
    tools: list[BaseTool],
    *,
    verbose: bool = True,
) -> Agent:
    """Create the DevOps & Docs Agent (Tech Writer + Release Engineer)."""
    return _build_agent("devops_docs", llm, tools, verbose=verbose)


def create_all_agents(
    *,
    settings: Settings | None = None,
    kg: KnowledgeGraphService | None = None,
    rag: RAGService | None = None,
    llm: Any | None = None,
) -> dict[str, Agent]:
    """Instantiate all five specialized CrewAI agents with shared LLM and role-scoped tools."""
    cfg = settings or get_settings()
    resolved_llm = llm if llm is not None else build_llm(cfg)
    tools_map = build_agent_tools(kg=kg, rag=rag)
    verbose = cfg.crew_verbose

    return {
        "requirements": create_requirements_agent(resolved_llm, tools_map["requirements"], verbose=verbose),
        "architect": create_architect_agent(resolved_llm, tools_map["architect"], verbose=verbose),
        "developer": create_developer_agent(resolved_llm, tools_map["developer"], verbose=verbose),
        "qa": create_qa_agent(resolved_llm, tools_map["qa"], verbose=verbose),
        "devops_docs": create_devops_docs_agent(resolved_llm, tools_map["devops_docs"], verbose=verbose),
    }


def list_agent_metadata() -> list[dict[str, Any]]:
    """Return safe, serializable metadata about all five agents for API/UI discovery."""
    metadata: list[dict[str, Any]] = []
    for key, spec in AGENT_SPECS.items():
        in_model, out_model = AGENT_SCHEMAS[key]
        metadata.append(
            {
                "key": key,
                "display_name": spec["display_name"],
                "role": spec["role"],
                "goal": spec["goal"],
                "input_schema": in_model.__name__,
                "output_schema": out_model.__name__,
            }
        )
    return metadata
