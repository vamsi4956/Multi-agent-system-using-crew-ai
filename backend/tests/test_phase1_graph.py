"""Unit tests (and optional Neo4j integration test) for Phase 1 knowledge graph layer."""

from __future__ import annotations

import os
from typing import Any

import pytest

from graph.queries import (
    build_get_node_query,
    build_impact_analysis_query,
    build_upsert_node_query,
    build_upsert_relationship_query,
)
from graph.schema import (
    ALLOWED_NODE_LABELS,
    ALLOWED_RELATIONSHIP_TYPES,
    SCHEMA_CONSTRAINTS,
    SCHEMA_INDEXES,
    GraphNode,
    NodeLabel,
    RelationshipType,
    describe_schema,
    validate_node_label,
    validate_relationship_type,
)
from graph.service import KnowledgeGraphError, KnowledgeGraphService, _sanitize_properties


class _FakeResult:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def __iter__(self):
        return iter(_FakeRecord(r) for r in self._rows)

    def single(self):
        return _FakeRecord(self._rows[0]) if self._rows else None

    def consume(self) -> None:
        return None


class _FakeRecord:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def data(self) -> dict[str, Any]:
        return self._payload

    def __getitem__(self, key: str) -> Any:
        return self._payload[key]


class _FakeTx:
    def __init__(self, handler) -> None:
        self._handler = handler

    def run(self, cypher: str, params: dict[str, Any] | None = None) -> _FakeResult:
        return _FakeResult(self._handler(cypher, params or {}))


class _FakeSession:
    def __init__(self, handler) -> None:
        self._handler = handler

    def __enter__(self) -> _FakeSession:
        return self

    def __exit__(self, _exc_type, _exc, _tb) -> None:
        return None

    def run(self, cypher: str, params: dict[str, Any] | None = None) -> _FakeResult:
        return _FakeResult(self._handler(cypher, params or {}))

    def execute_read(self, fn):
        return fn(_FakeTx(self._handler))

    def execute_write(self, fn):
        return fn(_FakeTx(self._handler))


class _FakeDriver:
    def __init__(self, handler) -> None:
        self.handler = handler
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def verify_connectivity(self) -> None:
        return None

    def session(self, database: str | None = None) -> _FakeSession:
        def wrapped(cypher: str, params: dict[str, Any]) -> list[dict[str, Any]]:
            self.calls.append((cypher, params))
            return self.handler(cypher, params)

        return _FakeSession(wrapped)

    def close(self) -> None:
        return None


# --- Schema Validation Tests ---


def test_schema_contains_all_required_labels_and_relationships() -> None:
    expected_labels = {
        "Requirement",
        "UserStory",
        "Service",
        "APIEndpoint",
        "DatabaseModel",
        "Function",
        "File",
        "Library",
        "TestCase",
        "Document",
    }
    expected_rels = {
        "IMPLEMENTED_BY",
        "EXPOSES",
        "DEPENDS_ON",
        "CALLS",
        "IMPORTS",
        "VERIFIES",
        "DERIVED_FROM",
        "DOCUMENTED_BY",
    }
    assert ALLOWED_NODE_LABELS == expected_labels
    assert ALLOWED_RELATIONSHIP_TYPES == expected_rels
    assert len(SCHEMA_CONSTRAINTS) == len(expected_labels)
    assert len(SCHEMA_INDEXES) >= len(expected_labels)

    summary = describe_schema()
    assert summary["constraints_count"] == 10


def test_cypher_injection_rejected_by_allowlist() -> None:
    with pytest.raises(ValueError, match="Invalid node label"):
        validate_node_label("Requirement) MATCH (x) DELETE x //")
    with pytest.raises(ValueError, match="Invalid relationship type"):
        validate_relationship_type("CALLS]->() MATCH (n) DETACH DELETE n //")
    with pytest.raises(ValueError, match="Invalid node label"):
        build_upsert_node_query("BadLabel")
    with pytest.raises(ValueError, match="Invalid relationship type"):
        build_upsert_relationship_query("Service", "EVIL", "APIEndpoint")
    with pytest.raises(ValueError, match="Invalid node label"):
        build_get_node_query("User; DROP")


def test_impact_query_clamps_depth_and_filters_libraries() -> None:
    query = build_impact_analysis_query(99)
    assert "*1..10" in query
    assert "NOT affected:Library" in query
    assert "mid:Library" in query


def test_sanitize_properties_serializes_nested_dicts_and_excludes_id() -> None:
    cleaned = _sanitize_properties(
        {"id": "overwrite-attempt", "name": "Checkout", "meta": {"tier": 1}, "empty": None}
    )
    assert "id" not in cleaned
    assert "empty" not in cleaned
    assert cleaned["name"] == "Checkout"
    assert cleaned["meta"] == '{"tier": 1}'


# --- Service Unit Tests (mocked Neo4j driver) ---


def test_initialize_schema_runs_all_constraints_and_indexes() -> None:
    driver = _FakeDriver(lambda _cypher, _params: [])
    kg = KnowledgeGraphService(driver=driver)
    counts = kg.initialize_schema()

    assert counts["constraints"] == len(SCHEMA_CONSTRAINTS)
    assert counts["indexes"] == len(SCHEMA_INDEXES)
    assert len(driver.calls) == len(SCHEMA_CONSTRAINTS) + len(SCHEMA_INDEXES)


def test_upsert_node_and_relationship_use_parameters() -> None:
    def handler(cypher: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        if "MERGE (n:Requirement" in cypher:
            return [{"labels": ["Requirement"], "props": {"id": params["id"], **params["props"]}}]
        if "MERGE (a)-[r:VERIFIES]->(b)" in cypher:
            return [
                {
                    "source_id": params["source_id"],
                    "source_labels": ["TestCase"],
                    "target_id": params["target_id"],
                    "target_labels": ["Requirement"],
                    "type": "VERIFIES",
                    "props": params["props"],
                }
            ]
        return []

    driver = _FakeDriver(handler)
    kg = KnowledgeGraphService(driver=driver)

    node = kg.upsert_node(
        NodeLabel.REQUIREMENT,
        "REQ-1",
        {"title": "Checkout payment", "id": "hack"},
    )
    assert node.id == "REQ-1"
    assert node.label == NodeLabel.REQUIREMENT
    assert node.properties["title"] == "Checkout payment"
    assert "id" not in driver.calls[0][1]["props"]

    edge = kg.upsert_relationship(
        NodeLabel.TEST_CASE,
        "TC-1",
        RelationshipType.VERIFIES,
        NodeLabel.REQUIREMENT,
        "REQ-1",
        {"run_id": "run-1"},
    )
    assert edge.type == RelationshipType.VERIFIES
    assert edge.id == "TC-1:VERIFIES:REQ-1"


def test_analyze_impact_groups_artifacts_and_builds_plan() -> None:
    def handler(_cypher: str, _params: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            {
                "root_labels": ["Requirement"],
                "labels": ["Service"],
                "props": {"id": "SVC-1", "name": "CheckoutService"},
            },
            {
                "root_labels": ["Requirement"],
                "labels": ["APIEndpoint"],
                "props": {"id": "EP-1", "path": "/checkout"},
            },
            {
                "root_labels": ["Requirement"],
                "labels": ["Function"],
                "props": {"id": "FN-1", "name": "process_checkout"},
            },
            {
                "root_labels": ["Requirement"],
                "labels": ["TestCase"],
                "props": {"id": "TC-1", "status": "passed"},
            },
        ]

    kg = KnowledgeGraphService(driver=_FakeDriver(handler))
    result = kg.analyze_impact("REQ-1", max_depth=5)

    assert result.root_id == "REQ-1"
    assert result.total_impacted == 4
    assert [n.id for n in result.services] == ["SVC-1"]
    assert [n.id for n in result.endpoints] == ["EP-1"]
    assert [n.id for n in result.functions] == ["FN-1"]
    assert [n.id for n in result.test_cases] == ["TC-1"]
    assert len(result.regeneration_plan) == 3


def test_analyze_impact_missing_node_raises() -> None:
    kg = KnowledgeGraphService(driver=_FakeDriver(lambda _c, _p: []))
    with pytest.raises(KnowledgeGraphError, match="not found"):
        kg.analyze_impact("REQ-MISSING")


def test_traceability_coverage_calculation() -> None:
    def handler(_cypher: str, _params: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            {
                "total_requirements": 4,
                "verified_requirements": 3,
                "unverified_ids": ["REQ-4"],
            }
        ]

    kg = KnowledgeGraphService(driver=_FakeDriver(handler))
    cov = kg.get_traceability_coverage(run_id="run-1")
    assert cov["coverage_pct"] == 75.0
    assert cov["unverified_ids"] == ["REQ-4"]


@pytest.mark.skipif(
    os.getenv("NEO4J_INTEGRATION_TESTS") != "1",
    reason="Set NEO4J_INTEGRATION_TESTS=1 with running Neo4j to execute live test.",
)
def test_live_neo4j_roundtrip() -> None:
    run_id = "pytest-phase1-live"
    with KnowledgeGraphService() as kg:
        kg.initialize_schema()
        try:
            kg.upsert_nodes(
                [
                    GraphNode(
                        id="REQ-LIVE-1",
                        label=NodeLabel.REQUIREMENT,
                        properties={"title": "Live test requirement", "run_id": run_id},
                    ),
                    GraphNode(
                        id="TC-LIVE-1",
                        label=NodeLabel.TEST_CASE,
                        properties={"name": "test_live", "status": "passed", "run_id": run_id},
                    ),
                ]
            )
            kg.upsert_relationship(
                NodeLabel.TEST_CASE,
                "TC-LIVE-1",
                RelationshipType.VERIFIES,
                NodeLabel.REQUIREMENT,
                "REQ-LIVE-1",
            )
            cov = kg.get_traceability_coverage(run_id=run_id)
            assert cov["coverage_pct"] == 100.0
            impact = kg.analyze_impact("REQ-LIVE-1")
            assert impact.total_impacted == 1
        finally:
            kg.delete_run_subgraph(run_id)
