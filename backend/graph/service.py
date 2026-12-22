"""Neo4j Knowledge Graph service with safe parameterized Cypher operations."""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from neo4j import Driver, GraphDatabase
from neo4j.exceptions import Neo4jError

from app.config import Settings, get_settings
from graph.queries import (
    AFFECTED_TESTS_QUERY,
    ARCHITECTURE_SNAPSHOT_QUERY,
    CONTEXT_BY_KEYWORDS_QUERY,
    DELETE_RUN_SUBGRAPH_QUERY,
    NODE_COUNTS_QUERY,
    RELATIONSHIP_COUNTS_QUERY,
    REUSABLE_FUNCTIONS_QUERY,
    SUBGRAPH_BY_RUN_QUERY,
    TRACEABILITY_COVERAGE_QUERY,
    TRACEABILITY_MATRIX_QUERY,
    build_get_node_query,
    build_impact_analysis_query,
    build_upsert_node_query,
    build_upsert_relationship_query,
)
from graph.schema import (
    SCHEMA_CONSTRAINTS,
    SCHEMA_INDEXES,
    GraphEdge,
    GraphNode,
    GraphStats,
    ImpactAnalysisResult,
    NodeLabel,
    RelationshipType,
    Subgraph,
    TraceabilityRow,
    validate_node_label,
    validate_relationship_type,
)

logger = logging.getLogger(__name__)


class KnowledgeGraphError(RuntimeError):
    """Raised when a Neo4j knowledge graph operation fails."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sanitize_property_value(value: Any) -> Any:
    """Convert unsupported Neo4j property types (e.g., nested dicts) to JSON strings."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, list):
        if all(isinstance(item, (bool, int, float, str)) for item in value):
            return value
        return [json.dumps(item) if isinstance(item, (dict, list)) else str(item) for item in value]
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _sanitize_properties(props: dict[str, Any] | None, *, exclude_id: bool = True) -> dict[str, Any]:
    """Return a Neo4j-safe copy of node/relationship properties."""
    if not props:
        return {}
    sanitized: dict[str, Any] = {}
    for key, value in props.items():
        if exclude_id and key == "id":
            continue
        if value is not None:
            sanitized[key] = _sanitize_property_value(value)
    return sanitized


def _pick_primary_label(labels: Sequence[str]) -> NodeLabel:
    """Pick the first schema-recognized label from a Neo4j label list."""
    for label in labels:
        try:
            return NodeLabel(label)
        except ValueError:
            continue
    return NodeLabel.DOCUMENT


def _record_to_node(labels: Sequence[str], props: dict[str, Any]) -> GraphNode:
    """Convert raw Neo4j labels and properties into a GraphNode model."""
    node_id = str(props.get("id", ""))
    cleaned = {k: v for k, v in props.items() if k != "id"}
    return GraphNode(id=node_id, label=_pick_primary_label(labels), properties=cleaned)


class KnowledgeGraphService:
    """High-level repository over Neo4j 5 for all software engineering artifacts."""

    def __init__(
        self,
        uri: str | None = None,
        user: str | None = None,
        password: str | None = None,
        database: str | None = None,
        *,
        settings: Settings | None = None,
        driver: Driver | None = None,
    ) -> None:
        cfg = settings or get_settings()
        self.uri = uri or cfg.neo4j_uri
        self.user = user or cfg.neo4j_user
        self.password = password or cfg.neo4j_password
        self.database = database or cfg.neo4j_database
        self._owns_driver = driver is None
        self._driver: Driver | None = driver

    @property
    def driver(self) -> Driver:
        """Lazily create and return the underlying Neo4j driver."""
        if self._driver is None:
            self._driver = GraphDatabase.driver(self.uri, auth=(self.user, self.password))
        return self._driver

    def __enter__(self) -> KnowledgeGraphService:
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.close()

    def close(self) -> None:
        """Close the Neo4j driver if this service owns it."""
        if self._owns_driver and self._driver is not None:
            self._driver.close()
            self._driver = None

    def health_check(self) -> dict[str, Any]:
        """Verify connectivity to Neo4j and return status details."""
        try:
            self.driver.verify_connectivity()
            return {"status": "ok", "uri": self.uri, "database": self.database}
        except Exception as exc:
            logger.warning("Neo4j health check failed: %s", exc)
            return {"status": "error", "uri": self.uri, "database": self.database, "error": str(exc)}

    def initialize_schema(self) -> dict[str, int]:
        """Create all uniqueness constraints and indexes idempotently."""
        try:
            with self.driver.session(database=self.database) as session:
                for statement in SCHEMA_CONSTRAINTS:
                    session.run(statement).consume()
                for statement in SCHEMA_INDEXES:
                    session.run(statement).consume()
            logger.info(
                "Initialized Neo4j schema (%d constraints, %d indexes)",
                len(SCHEMA_CONSTRAINTS),
                len(SCHEMA_INDEXES),
            )
            return {
                "constraints": len(SCHEMA_CONSTRAINTS),
                "indexes": len(SCHEMA_INDEXES),
            }
        except Neo4jError as exc:
            raise KnowledgeGraphError(f"Failed to initialize Neo4j schema: {exc}") from exc

    # --- Low-level safe helpers ---

    def execute_read(self, cypher: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Execute a parameterized read-only Cypher query."""
        try:
            with self.driver.session(database=self.database) as session:
                return session.execute_read(
                    lambda tx: [record.data() for record in tx.run(cypher, params or {})]
                )
        except Neo4jError as exc:
            raise KnowledgeGraphError(f"Read query failed: {exc}") from exc

    def execute_write(self, cypher: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Execute a parameterized write Cypher query in a write transaction."""
        try:
            with self.driver.session(database=self.database) as session:
                return session.execute_write(
                    lambda tx: [record.data() for record in tx.run(cypher, params or {})]
                )
        except Neo4jError as exc:
            raise KnowledgeGraphError(f"Write query failed: {exc}") from exc

    def execute_write_statements(
        self, statements: Sequence[str], params: dict[str, Any] | None = None
    ) -> int:
        """Execute a batch of Cypher statements atomically in a single write transaction."""
        cleaned = [stmt.strip() for stmt in statements if stmt and stmt.strip()]
        if not cleaned:
            return 0
        try:
            with self.driver.session(database=self.database) as session:

                def _run_batch(tx: Any) -> int:
                    for stmt in cleaned:
                        tx.run(stmt, params or {}).consume()
                    return len(cleaned)

                return session.execute_write(_run_batch)
        except Neo4jError as exc:
            raise KnowledgeGraphError(f"Batch write failed: {exc}") from exc

    # --- CRUD Operations ---

    def upsert_node(
        self,
        label: str | NodeLabel,
        node_id: str,
        properties: dict[str, Any] | None = None,
    ) -> GraphNode:
        """Create or update a node with strict label validation and parameterized properties."""
        safe_label = validate_node_label(label)
        if not node_id or not node_id.strip():
            raise ValueError("node_id must be a non-empty string.")

        query = build_upsert_node_query(safe_label)
        params = {
            "id": node_id.strip(),
            "props": _sanitize_properties(properties),
            "now": _utc_now_iso(),
        }
        rows = self.execute_write(query, params)
        if not rows:
            raise KnowledgeGraphError(f"Upsert returned no record for {safe_label}({node_id}).")
        return _record_to_node(rows[0]["labels"], rows[0]["props"])

    def upsert_nodes(self, nodes: Sequence[GraphNode]) -> list[GraphNode]:
        """Batch upsert multiple GraphNode instances in one write transaction."""
        if not nodes:
            return []
        now = _utc_now_iso()
        try:
            with self.driver.session(database=self.database) as session:

                def _batch(tx: Any) -> list[GraphNode]:
                    results: list[GraphNode] = []
                    for node in nodes:
                        query = build_upsert_node_query(node.label.value)
                        record = tx.run(
                            query,
                            {
                                "id": node.id.strip(),
                                "props": _sanitize_properties(node.properties),
                                "now": now,
                            },
                        ).single()
                        if record is not None:
                            results.append(_record_to_node(record["labels"], record["props"]))
                    return results

                return session.execute_write(_batch)
        except Neo4jError as exc:
            raise KnowledgeGraphError(f"Batch node upsert failed: {exc}") from exc

    def get_node(self, node_id: str, label: str | NodeLabel | None = None) -> GraphNode | None:
        """Fetch a single node by logical ID, optionally scoped to a label."""
        query = build_get_node_query(validate_node_label(label) if label is not None else None)
        rows = self.execute_read(query, {"id": node_id})
        if not rows:
            return None
        return _record_to_node(rows[0]["labels"], rows[0]["props"])

    def upsert_relationship(
        self,
        source_label: str | NodeLabel,
        source_id: str,
        rel_type: str | RelationshipType,
        target_label: str | NodeLabel,
        target_id: str,
        properties: dict[str, Any] | None = None,
        *,
        merge_endpoints: bool = False,
    ) -> GraphEdge:
        """Create or update a typed relationship between two nodes."""
        safe_src = validate_node_label(source_label)
        safe_rel = validate_relationship_type(rel_type)
        safe_dst = validate_node_label(target_label)

        query = build_upsert_relationship_query(
            safe_src, safe_rel, safe_dst, merge_endpoints=merge_endpoints
        )
        params = {
            "source_id": source_id.strip(),
            "target_id": target_id.strip(),
            "props": _sanitize_properties(properties, exclude_id=False),
            "now": _utc_now_iso(),
        }
        rows = self.execute_write(query, params)
        if not rows:
            raise KnowledgeGraphError(
                f"Could not create relationship ({safe_src}:{source_id})"
                f"-[:{safe_rel}]->({safe_dst}:{target_id}). Ensure both nodes exist."
            )
        row = rows[0]
        edge_id = f"{row['source_id']}:{row['type']}:{row['target_id']}"
        return GraphEdge(
            id=edge_id,
            source_id=row["source_id"],
            source_label=row["source_labels"][0] if row["source_labels"] else safe_src,
            target_id=row["target_id"],
            target_label=row["target_labels"][0] if row["target_labels"] else safe_dst,
            type=RelationshipType(row["type"]),
            properties=dict(row.get("props") or {}),
        )

    # --- Context Lookup ---

    def get_context_for_keywords(self, keywords: Sequence[str], limit: int = 25) -> Subgraph:
        """Retrieve nodes matching any keyword plus their immediate non-Library neighbors."""
        cleaned = [kw.strip() for kw in keywords if kw and kw.strip()]
        if not cleaned:
            return Subgraph()

        rows = self.execute_read(
            CONTEXT_BY_KEYWORDS_QUERY,
            {"keywords": cleaned, "limit": max(1, min(int(limit), 100))},
        )
        nodes_by_id: dict[str, GraphNode] = {}
        edges_by_id: dict[str, GraphEdge] = {}

        for row in rows:
            if row.get("n_props"):
                node = _record_to_node(row["n_labels"], row["n_props"])
                nodes_by_id[node.id] = node
            if row.get("m_props"):
                neighbor = _record_to_node(row["m_labels"], row["m_props"])
                nodes_by_id[neighbor.id] = neighbor
            if row.get("r_type") and row.get("r_source_id") and row.get("r_target_id"):
                edge_id = f"{row['r_source_id']}:{row['r_type']}:{row['r_target_id']}"
                edges_by_id[edge_id] = GraphEdge(
                    id=edge_id,
                    source_id=row["r_source_id"],
                    source_label=row["r_source_labels"][0] if row.get("r_source_labels") else "",
                    target_id=row["r_target_id"],
                    target_label=row["r_target_labels"][0] if row.get("r_target_labels") else "",
                    type=RelationshipType(row["r_type"]),
                    properties=dict(row.get("r_props") or {}),
                )

        return Subgraph(nodes=list(nodes_by_id.values()), edges=list(edges_by_id.values()))

    def find_reusable_functions(
        self, keywords: Sequence[str] | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        """List existing Function nodes so the Developer agent reuses utilities."""
        cleaned = [kw.strip() for kw in (keywords or []) if kw and kw.strip()]
        return self.execute_read(
            REUSABLE_FUNCTIONS_QUERY,
            {"keywords": cleaned, "limit": max(1, min(int(limit), 200))},
        )

    def get_architecture_snapshot(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return existing services, exposed endpoints, models, and dependencies."""
        rows = self.execute_read(
            ARCHITECTURE_SNAPSHOT_QUERY,
            {"limit": max(1, min(int(limit), 200))},
        )
        # Filter out empty dicts produced by Neo4j collect() over OPTIONAL MATCH nulls.
        snapshot: list[dict[str, Any]] = []
        for row in rows:
            snapshot.append(
                {
                    "service": row.get("service") or {},
                    "endpoints": [ep for ep in (row.get("endpoints") or []) if ep],
                    "models": [m for m in (row.get("models") or []) if m],
                    "depends_on_services": [d for d in (row.get("depends_on_services") or []) if d],
                }
            )
        return snapshot

    def get_subgraph(self, run_id: str | None = None, limit: int = 250) -> Subgraph:
        """Fetch a graph slice (optionally scoped to a run_id) for UI visualization."""
        rows = self.execute_read(
            SUBGRAPH_BY_RUN_QUERY,
            {"run_id": run_id, "limit": max(1, min(int(limit), 1000))},
        )
        if not rows:
            return Subgraph()

        raw_nodes = rows[0].get("nodes") or []
        raw_edges = rows[0].get("edges") or []

        nodes = [_record_to_node(item["labels"], item["props"]) for item in raw_nodes if item]
        edges: list[GraphEdge] = []
        for rel in raw_edges:
            if not rel or not rel.get("type"):
                continue
            edge_id = f"{rel['source_id']}:{rel['type']}:{rel['target_id']}"
            edges.append(
                GraphEdge(
                    id=edge_id,
                    source_id=rel["source_id"],
                    source_label=rel["source_labels"][0] if rel.get("source_labels") else "",
                    target_id=rel["target_id"],
                    target_label=rel["target_labels"][0] if rel.get("target_labels") else "",
                    type=RelationshipType(rel["type"]),
                    properties=dict(rel.get("props") or {}),
                )
            )
        return Subgraph(nodes=nodes, edges=edges)

    # --- Traceability & Coverage ---

    def get_traceability_matrix(self, run_id: str | None = None) -> list[TraceabilityRow]:
        """Return end-to-end traceability rows anchored on Requirement nodes."""
        rows = self.execute_read(TRACEABILITY_MATRIX_QUERY, {"run_id": run_id})
        results: list[TraceabilityRow] = []
        for row in rows:
            passing = [item for item in (row.get("passing_tests") or []) if item]
            results.append(
                TraceabilityRow(
                    requirement_id=row["requirement_id"],
                    requirement_title=row.get("requirement_title", ""),
                    requirement_status=row.get("requirement_status", ""),
                    user_stories=[i for i in (row.get("user_stories") or []) if i],
                    services=[i for i in (row.get("services") or []) if i],
                    endpoints=[i for i in (row.get("endpoints") or []) if i],
                    database_models=[i for i in (row.get("database_models") or []) if i],
                    functions=[i for i in (row.get("functions") or []) if i],
                    test_cases=[i for i in (row.get("test_cases") or []) if i],
                    passing_tests=passing,
                    documents=[i for i in (row.get("documents") or []) if i],
                    is_verified=len(passing) > 0,
                )
            )
        return results

    def get_traceability_coverage(self, run_id: str | None = None) -> dict[str, Any]:
        """Compute requirement-to-verified-test traceability coverage percentage."""
        rows = self.execute_read(TRACEABILITY_COVERAGE_QUERY, {"run_id": run_id})
        if not rows:
            return {
                "total_requirements": 0,
                "verified_requirements": 0,
                "coverage_pct": 0.0,
                "unverified_ids": [],
            }
        total = int(rows[0].get("total_requirements") or 0)
        verified = int(rows[0].get("verified_requirements") or 0)
        coverage = round((verified / total) * 100.0, 2) if total > 0 else 0.0
        return {
            "total_requirements": total,
            "verified_requirements": verified,
            "coverage_pct": coverage,
            "unverified_ids": list(rows[0].get("unverified_ids") or []),
        }

    # --- Impact Analysis ---

    def analyze_impact(self, root_id: str, max_depth: int = 6) -> ImpactAnalysisResult:
        """Find all downstream artifacts affected when a Requirement or node changes."""
        safe_depth = max(1, min(int(max_depth), 10))
        query = build_impact_analysis_query(safe_depth)
        rows = self.execute_read(query, {"root_id": root_id})

        if not rows:
            existing = self.get_node(root_id)
            if existing is None:
                raise KnowledgeGraphError(f"Node '{root_id}' was not found in the knowledge graph.")
            return ImpactAnalysisResult(
                root_id=existing.id,
                root_label=existing.label.value,
                max_depth=safe_depth,
                regeneration_plan=[],
            )

        root_labels = rows[0].get("root_labels") or []
        root_label = root_labels[0] if root_labels else "Unknown"

        buckets: dict[NodeLabel, dict[str, GraphNode]] = {label: {} for label in NodeLabel}
        for row in rows:
            node = _record_to_node(row["labels"], row["props"])
            buckets[node.label][node.id] = node

        user_stories = list(buckets[NodeLabel.USER_STORY].values())
        services = list(buckets[NodeLabel.SERVICE].values())
        endpoints = list(buckets[NodeLabel.API_ENDPOINT].values())
        models = list(buckets[NodeLabel.DATABASE_MODEL].values())
        functions = list(buckets[NodeLabel.FUNCTION].values())
        files = list(buckets[NodeLabel.FILE].values())
        test_cases = list(buckets[NodeLabel.TEST_CASE].values())
        documents = list(buckets[NodeLabel.DOCUMENT].values())

        total = sum(
            len(items)
            for items in (user_stories, services, endpoints, models, functions, files, test_cases, documents)
        )

        # Ordered regeneration plan matching the software engineering pipeline.
        regeneration_plan: list[str] = []
        if user_stories:
            regeneration_plan.append(
                f"Review/update {len(user_stories)} user story node(s): {[n.id for n in user_stories]}"
            )
        if services or endpoints or models:
            regeneration_plan.append(
                f"Update contracts/schema for {len(services)} service(s), "
                f"{len(endpoints)} endpoint(s), {len(models)} DB model(s)"
            )
        if functions or files:
            regeneration_plan.append(
                f"Regenerate code for {len(functions)} function(s) across {len(files)} file(s)"
            )
        if test_cases:
            regeneration_plan.append(
                f"Re-run/update {len(test_cases)} test case(s): {[n.id for n in test_cases]}"
            )
        if documents:
            regeneration_plan.append(
                f"Refresh {len(documents)} document(s): {[n.id for n in documents]}"
            )

        return ImpactAnalysisResult(
            root_id=root_id,
            root_label=root_label,
            max_depth=safe_depth,
            user_stories=user_stories,
            services=services,
            endpoints=endpoints,
            database_models=models,
            functions=functions,
            files=files,
            test_cases=test_cases,
            documents=documents,
            total_impacted=total,
            regeneration_plan=regeneration_plan,
        )

    def get_affected_tests(self, node_id: str) -> list[dict[str, Any]]:
        """Return test cases that verify or indirectly cover the given artifact ID."""
        return self.execute_read(AFFECTED_TESTS_QUERY, {"node_id": node_id})

    # --- Stats & Maintenance ---

    def get_stats(self) -> GraphStats:
        """Return node and relationship counts grouped by label/type."""
        node_rows = self.execute_read(NODE_COUNTS_QUERY)
        rel_rows = self.execute_read(RELATIONSHIP_COUNTS_QUERY)
        node_counts = {row["label"]: int(row["count"]) for row in node_rows}
        rel_counts = {row["type"]: int(row["count"]) for row in rel_rows}
        return GraphStats(
            node_counts=node_counts,
            relationship_counts=rel_counts,
            total_nodes=sum(node_counts.values()),
            total_relationships=sum(rel_counts.values()),
        )

    def delete_run_subgraph(self, run_id: str) -> int:
        """Delete all nodes (and incident edges) associated with a specific run_id."""
        if not run_id or not run_id.strip():
            raise ValueError("run_id must be a non-empty string.")
        rows = self.execute_write(DELETE_RUN_SUBGRAPH_QUERY, {"run_id": run_id.strip()})
        return int(rows[0]["deleted_count"]) if rows else 0
