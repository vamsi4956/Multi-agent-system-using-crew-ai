"""Knowledge graph schema definitions, validation, constraints, and Pydantic models."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class NodeLabel(StrEnum):
    """Allowed Neo4j node labels in the software engineering knowledge graph."""

    REQUIREMENT = "Requirement"
    USER_STORY = "UserStory"
    SERVICE = "Service"
    API_ENDPOINT = "APIEndpoint"
    DATABASE_MODEL = "DatabaseModel"
    FUNCTION = "Function"
    FILE = "File"
    LIBRARY = "Library"
    TEST_CASE = "TestCase"
    DOCUMENT = "Document"


class RelationshipType(StrEnum):
    """Allowed Neo4j relationship types connecting software artifacts."""

    IMPLEMENTED_BY = "IMPLEMENTED_BY"
    EXPOSES = "EXPOSES"
    DEPENDS_ON = "DEPENDS_ON"
    CALLS = "CALLS"
    IMPORTS = "IMPORTS"
    VERIFIES = "VERIFIES"
    DERIVED_FROM = "DERIVED_FROM"
    DOCUMENTED_BY = "DOCUMENTED_BY"


ALLOWED_NODE_LABELS: frozenset[str] = frozenset(label.value for label in NodeLabel)
ALLOWED_RELATIONSHIP_TYPES: frozenset[str] = frozenset(rel.value for rel in RelationshipType)

# Recommended canonical relationship patterns (used to guide the Architect agent & docs).
CANONICAL_RELATIONSHIP_PATTERNS: list[dict[str, str]] = [
    {"from": "UserStory", "type": "DERIVED_FROM", "to": "Requirement"},
    {"from": "Requirement", "type": "IMPLEMENTED_BY", "to": "Service"},
    {"from": "UserStory", "type": "IMPLEMENTED_BY", "to": "Service"},
    {"from": "Service", "type": "EXPOSES", "to": "APIEndpoint"},
    {"from": "APIEndpoint", "type": "IMPLEMENTED_BY", "to": "Function"},
    {"from": "Service", "type": "DEPENDS_ON", "to": "DatabaseModel"},
    {"from": "Function", "type": "DEPENDS_ON", "to": "DatabaseModel"},
    {"from": "Service", "type": "DEPENDS_ON", "to": "Service"},
    {"from": "Function", "type": "CALLS", "to": "Function"},
    {"from": "File", "type": "IMPORTS", "to": "Library"},
    {"from": "File", "type": "IMPORTS", "to": "File"},
    {"from": "Function", "type": "IMPORTS", "to": "Library"},
    {"from": "Function", "type": "IMPLEMENTED_BY", "to": "File"},
    {"from": "TestCase", "type": "VERIFIES", "to": "Requirement"},
    {"from": "TestCase", "type": "VERIFIES", "to": "APIEndpoint"},
    {"from": "TestCase", "type": "VERIFIES", "to": "Function"},
    {"from": "Requirement", "type": "DOCUMENTED_BY", "to": "Document"},
    {"from": "Service", "type": "DOCUMENTED_BY", "to": "Document"},
    {"from": "APIEndpoint", "type": "DOCUMENTED_BY", "to": "Document"},
]

# Neo4j 5 uniqueness constraints (one per node label on logical identifier `id`).
SCHEMA_CONSTRAINTS: list[str] = [
    (
        f"CREATE CONSTRAINT constraint_{label.value.lower()}_id IF NOT EXISTS "
        f"FOR (n:{label.value}) REQUIRE n.id IS UNIQUE"
    )
    for label in NodeLabel
]

# Neo4j 5 indexes for frequent lookup, traceability, and impact analysis filters.
SCHEMA_INDEXES: list[str] = [
    # Per-label run_id indexes for fast run-scoped subgraph queries and cleanup.
    *[
        (
            f"CREATE INDEX index_{label.value.lower()}_run_id IF NOT EXISTS "
            f"FOR (n:{label.value}) ON (n.run_id)"
        )
        for label in NodeLabel
    ],
    # Domain property indexes.
    "CREATE INDEX index_requirement_status IF NOT EXISTS FOR (n:Requirement) ON (n.status)",
    "CREATE INDEX index_requirement_title IF NOT EXISTS FOR (n:Requirement) ON (n.title)",
    "CREATE INDEX index_userstory_title IF NOT EXISTS FOR (n:UserStory) ON (n.title)",
    "CREATE INDEX index_service_name IF NOT EXISTS FOR (n:Service) ON (n.name)",
    "CREATE INDEX index_apiendpoint_path IF NOT EXISTS FOR (n:APIEndpoint) ON (n.path)",
    "CREATE INDEX index_apiendpoint_method IF NOT EXISTS FOR (n:APIEndpoint) ON (n.method)",
    "CREATE INDEX index_databasemodel_name IF NOT EXISTS FOR (n:DatabaseModel) ON (n.name)",
    "CREATE INDEX index_function_name IF NOT EXISTS FOR (n:Function) ON (n.name)",
    "CREATE INDEX index_file_path IF NOT EXISTS FOR (n:File) ON (n.path)",
    "CREATE INDEX index_library_name IF NOT EXISTS FOR (n:Library) ON (n.name)",
    "CREATE INDEX index_testcase_status IF NOT EXISTS FOR (n:TestCase) ON (n.status)",
    "CREATE INDEX index_document_title IF NOT EXISTS FOR (n:Document) ON (n.title)",
]


def validate_node_label(label: str | NodeLabel) -> str:
    """Validate a node label against the strict schema allowlist."""
    value = label.value if isinstance(label, NodeLabel) else str(label).strip()
    if value not in ALLOWED_NODE_LABELS:
        raise ValueError(
            f"Invalid node label '{value}'. Allowed labels: {sorted(ALLOWED_NODE_LABELS)}"
        )
    return value


def validate_relationship_type(rel_type: str | RelationshipType) -> str:
    """Validate a relationship type against the strict schema allowlist."""
    value = rel_type.value if isinstance(rel_type, RelationshipType) else str(rel_type).strip()
    if value not in ALLOWED_RELATIONSHIP_TYPES:
        raise ValueError(
            f"Invalid relationship type '{value}'. "
            f"Allowed types: {sorted(ALLOWED_RELATIONSHIP_TYPES)}"
        )
    return value


class GraphNode(BaseModel):
    """Serializable representation of a knowledge graph node."""

    id: str = Field(..., min_length=1, description="Unique logical node identifier.")
    label: NodeLabel = Field(..., description="Schema-validated node label.")
    properties: dict[str, Any] = Field(
        default_factory=dict,
        description="Node properties (excluding reserved `id`).",
    )


class GraphEdge(BaseModel):
    """Serializable representation of a directed knowledge graph relationship."""

    id: str | None = Field(default=None, description="Unique edge identifier.")
    source_id: str = Field(..., min_length=1)
    source_label: str = Field(..., min_length=1)
    target_id: str = Field(..., min_length=1)
    target_label: str = Field(..., min_length=1)
    type: RelationshipType
    properties: dict[str, Any] = Field(default_factory=dict)


class Subgraph(BaseModel):
    """Graph slice returned for agent context lookup or dashboard visualization."""

    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)


class TraceabilityRow(BaseModel):
    """End-to-end traceability record anchored on a Requirement."""

    requirement_id: str
    requirement_title: str = ""
    requirement_status: str = ""
    user_stories: list[str] = Field(default_factory=list)
    services: list[str] = Field(default_factory=list)
    endpoints: list[str] = Field(default_factory=list)
    database_models: list[str] = Field(default_factory=list)
    functions: list[str] = Field(default_factory=list)
    test_cases: list[str] = Field(default_factory=list)
    passing_tests: list[str] = Field(default_factory=list)
    documents: list[str] = Field(default_factory=list)
    is_verified: bool = False


class ImpactAnalysisResult(BaseModel):
    """Artifacts impacted when a Requirement (or target node) changes."""

    root_id: str
    root_label: str
    max_depth: int
    user_stories: list[GraphNode] = Field(default_factory=list)
    services: list[GraphNode] = Field(default_factory=list)
    endpoints: list[GraphNode] = Field(default_factory=list)
    database_models: list[GraphNode] = Field(default_factory=list)
    functions: list[GraphNode] = Field(default_factory=list)
    files: list[GraphNode] = Field(default_factory=list)
    test_cases: list[GraphNode] = Field(default_factory=list)
    documents: list[GraphNode] = Field(default_factory=list)
    total_impacted: int = 0
    regeneration_plan: list[str] = Field(default_factory=list)


class GraphStats(BaseModel):
    """Summary counts of nodes and relationships currently stored in Neo4j."""

    node_counts: dict[str, int] = Field(default_factory=dict)
    relationship_counts: dict[str, int] = Field(default_factory=dict)
    total_nodes: int = 0
    total_relationships: int = 0


def describe_schema() -> dict[str, Any]:
    """Return a structured description of the schema for agents and API clients."""
    return {
        "nodes": [label.value for label in NodeLabel],
        "relationships": [rel.value for rel in RelationshipType],
        "canonical_patterns": CANONICAL_RELATIONSHIP_PATTERNS,
        "constraints_count": len(SCHEMA_CONSTRAINTS),
        "indexes_count": len(SCHEMA_INDEXES),
    }
