"""Strict Pydantic v2 input/output schemas for all five CrewAI agents."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from graph.schema import NodeLabel, RelationshipType

# =============================================================================
# Shared Artifact & Graph Models
# =============================================================================


class GeneratedFile(BaseModel):
    """A single generated source, test, config, or documentation file."""

    path: str = Field(..., min_length=1, description="Relative POSIX file path.")
    content: str = Field(..., description="Full file contents.")
    language: str = Field(default="text", description="Language or format identifier.")
    description: str = Field(default="", description="Short summary of the file purpose.")


class GraphNodeSpec(BaseModel):
    """Declarative knowledge graph node produced by an agent."""

    id: str = Field(..., min_length=1)
    label: NodeLabel
    properties: dict[str, Any] = Field(default_factory=dict)


class GraphEdgeSpec(BaseModel):
    """Declarative knowledge graph relationship produced by an agent."""

    source_label: NodeLabel
    source_id: str = Field(..., min_length=1)
    type: RelationshipType
    target_label: NodeLabel
    target_id: str = Field(..., min_length=1)
    properties: dict[str, Any] = Field(default_factory=dict)


class QAFailureItem(BaseModel):
    """Structured failure entry sent from QA back to the Developer agent."""

    test_name: str
    file_path: str = ""
    error_type: str = "AssertionError"
    message: str
    suggested_fix: str = ""


class QAReport(BaseModel):
    """Structured pytest execution report produced by the QA agent/sandbox."""

    passed: bool
    total_tests: int = Field(default=0, ge=0)
    passed_count: int = Field(default=0, ge=0)
    failed_count: int = Field(default=0, ge=0)
    coverage_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    logs: str = ""
    failures: list[QAFailureItem] = Field(default_factory=list)


# =============================================================================
# 1. Requirements Agent (Product Owner)
# =============================================================================


class GherkinScenario(BaseModel):
    """Behavior-Driven Development scenario attached to a user story."""

    title: str
    given: str
    when: str
    then: str


class RequirementNodeSpec(BaseModel):
    """Core functional or non-functional requirement extracted from user prompt."""

    id: str = Field(..., min_length=1, examples=["REQ-CHECKOUT-001"])
    title: str = Field(..., min_length=1)
    description: str
    priority: Literal["high", "medium", "low"] = "medium"
    acceptance_criteria: list[str] = Field(default_factory=list)


class UserStorySpec(BaseModel):
    """Agile user story derived from a Requirement."""

    id: str = Field(..., min_length=1, examples=["US-CHECKOUT-001"])
    requirement_id: str = Field(..., min_length=1)
    title: str
    as_a: str
    i_want: str
    so_that: str
    priority: Literal["high", "medium", "low"] = "medium"
    acceptance_criteria: list[str] = Field(default_factory=list)
    gherkin_scenarios: list[GherkinScenario] = Field(default_factory=list)


class RequirementsInput(BaseModel):
    """Input contract for the Requirements Agent."""

    run_id: str
    user_prompt: str = Field(..., min_length=1)
    existing_graph_context: dict[str, Any] = Field(default_factory=dict)
    rag_context: str = ""


class RequirementsOutput(BaseModel):
    """Output contract for the Requirements Agent."""

    feature_summary: str
    requirements: list[RequirementNodeSpec] = Field(default_factory=list)
    user_stories: list[UserStorySpec] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    requirement_nodes: list[GraphNodeSpec] = Field(default_factory=list)
    edges: list[GraphEdgeSpec] = Field(default_factory=list)


# =============================================================================
# 2. Architect Agent (System Architect)
# =============================================================================


class DatabaseField(BaseModel):
    """Column or attribute specification for a database model."""

    name: str
    field_type: str
    constraints: str = ""


class DatabaseModelSpec(BaseModel):
    """Logical database table/model definition."""

    id: str = Field(..., min_length=1, examples=["DBM-ORDER"])
    name: str
    table_name: str
    description: str = ""
    fields: list[DatabaseField] = Field(default_factory=list)


class ServiceSpec(BaseModel):
    """Logical software service or module."""

    id: str = Field(..., min_length=1, examples=["SVC-CHECKOUT"])
    name: str
    description: str = ""
    depends_on_services: list[str] = Field(default_factory=list)


class APIEndpointSpec(BaseModel):
    """REST API endpoint contract exposed by a service."""

    id: str = Field(..., min_length=1, examples=["EP-POST-CHECKOUT"])
    service_id: str
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    path: str = Field(..., min_length=1)
    summary: str
    request_schema: dict[str, Any] = Field(default_factory=dict)
    response_schema: dict[str, Any] = Field(default_factory=dict)
    function_id: str = ""


class FunctionSignature(BaseModel):
    """Target function contract to be implemented by the Developer agent."""

    id: str = Field(..., min_length=1, examples=["FN-PROCESS-CHECKOUT"])
    name: str
    file_path: str
    signature: str
    description: str = ""
    parameters: list[str] = Field(default_factory=list)
    return_type: str = "Any"


class ArchitectInput(BaseModel):
    """Input contract for the Architect Agent."""

    run_id: str
    requirements: list[RequirementNodeSpec] = Field(default_factory=list)
    user_stories: list[UserStorySpec] = Field(default_factory=list)
    graph_schema: dict[str, Any] = Field(default_factory=dict)
    existing_architecture: list[dict[str, Any]] = Field(default_factory=list)
    rag_context: str = ""


class ArchitectOutput(BaseModel):
    """Output contract for the Architect Agent."""

    architecture_summary: str
    openapi_yaml: str = ""
    openapi_json: dict[str, Any] = Field(default_factory=dict)
    services: list[ServiceSpec] = Field(default_factory=list)
    endpoints: list[APIEndpointSpec] = Field(default_factory=list)
    database_models: list[DatabaseModelSpec] = Field(default_factory=list)
    function_signatures: list[FunctionSignature] = Field(default_factory=list)
    db_schema_sql: str = ""
    cypher_statements: list[str] = Field(default_factory=list)
    nodes: list[GraphNodeSpec] = Field(default_factory=list)
    edges: list[GraphEdgeSpec] = Field(default_factory=list)


# =============================================================================
# 3. Developer Agent (Senior Engineer)
# =============================================================================


class DeveloperInput(BaseModel):
    """Input contract for the Developer Agent."""

    run_id: str
    target_language: str = "python"
    target_framework: str = "fastapi"
    architecture: ArchitectOutput
    related_subgraph: dict[str, Any] = Field(default_factory=dict)
    reusable_functions: list[dict[str, Any]] = Field(default_factory=list)
    rag_context: str = ""
    qa_feedback: QAReport | None = None
    iteration: int = Field(default=1, ge=1)


class DeveloperOutput(BaseModel):
    """Output contract for the Developer Agent."""

    summary: str
    files: list[GeneratedFile] = Field(default_factory=list)
    reused_functions: list[str] = Field(default_factory=list)
    graph_nodes: list[GraphNodeSpec] = Field(default_factory=list)
    graph_edges: list[GraphEdgeSpec] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


# =============================================================================
# 4. QA Agent (Test Engineer)
# =============================================================================


class TestCaseSpec(BaseModel):
    """Traceable automated test case metadata."""

    __test__ = False

    id: str = Field(..., min_length=1, examples=["TC-CHECKOUT-001"])
    name: str
    file_path: str
    requirement_ids: list[str] = Field(default_factory=list)
    endpoint_ids: list[str] = Field(default_factory=list)
    status: Literal["passed", "failed", "error", "pending"] = "pending"
    error_message: str = ""


class QAInput(BaseModel):
    """Input contract for the QA Agent."""

    run_id: str
    generated_files: list[GeneratedFile] = Field(default_factory=list)
    requirements: list[RequirementNodeSpec] = Field(default_factory=list)
    user_stories: list[UserStorySpec] = Field(default_factory=list)
    openapi_yaml: str = ""
    iteration: int = Field(default=1, ge=1)


class QAOutput(BaseModel):
    """Output contract for the QA Agent."""

    summary: str
    test_files: list[GeneratedFile] = Field(default_factory=list)
    test_cases: list[TestCaseSpec] = Field(default_factory=list)
    report: QAReport
    verifies_edges: list[GraphEdgeSpec] = Field(default_factory=list)


# =============================================================================
# 5. DevOps & Docs Agent (Tech Writer + Release Engineer)
# =============================================================================


class DevOpsDocsInput(BaseModel):
    """Input contract for the DevOps & Docs Agent."""

    run_id: str
    project_name: str
    verified_files: list[GeneratedFile] = Field(default_factory=list)
    test_report: QAReport
    openapi_yaml: str = ""
    graph_context: dict[str, Any] = Field(default_factory=dict)


class DevOpsDocsOutput(BaseModel):
    """Output contract for the DevOps & Docs Agent."""

    summary: str
    readme_md: str
    api_md: str
    swagger_html: str
    dockerfile: str
    docker_compose_yml: str
    github_actions_yml: str
    additional_files: list[GeneratedFile] = Field(default_factory=list)

    def to_generated_files(self) -> list[GeneratedFile]:
        """Materialize all documentation and DevOps outputs as standard GeneratedFile entries."""
        files = [
            GeneratedFile(
                path="README.md",
                content=self.readme_md,
                language="markdown",
                description="Project overview, setup, and usage guide.",
            ),
            GeneratedFile(
                path="docs/API.md",
                content=self.api_md,
                language="markdown",
                description="API endpoint reference and payload examples.",
            ),
            GeneratedFile(
                path="docs/swagger.html",
                content=self.swagger_html,
                language="html",
                description="Interactive Swagger UI page for the OpenAPI contract.",
            ),
            GeneratedFile(
                path="Dockerfile",
                content=self.dockerfile,
                language="dockerfile",
                description="Container image definition for the generated service.",
            ),
            GeneratedFile(
                path="docker-compose.yml",
                content=self.docker_compose_yml,
                language="yaml",
                description="Local multi-service orchestration file.",
            ),
            GeneratedFile(
                path=".github/workflows/ci.yml",
                content=self.github_actions_yml,
                language="yaml",
                description="GitHub Actions CI/CD workflow for lint, test, and build.",
            ),
        ]
        files.extend(self.additional_files)
        return files


AGENT_SCHEMAS: dict[str, tuple[type[BaseModel], type[BaseModel]]] = {
    "requirements": (RequirementsInput, RequirementsOutput),
    "architect": (ArchitectInput, ArchitectOutput),
    "developer": (DeveloperInput, DeveloperOutput),
    "qa": (QAInput, QAOutput),
    "devops_docs": (DevOpsDocsInput, DevOpsDocsOutput),
}
