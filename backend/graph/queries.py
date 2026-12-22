"""Ready-made parameterized Cypher queries for context, traceability, and impact analysis."""

from __future__ import annotations

from graph.schema import validate_node_label, validate_relationship_type

# --- Context Lookup Queries ---

CONTEXT_BY_KEYWORDS_QUERY = """
MATCH (n)
WHERE any(kw IN $keywords WHERE
    toLower(coalesce(n.id, '')) CONTAINS toLower(kw) OR
    toLower(coalesce(n.title, '')) CONTAINS toLower(kw) OR
    toLower(coalesce(n.name, '')) CONTAINS toLower(kw) OR
    toLower(coalesce(n.description, '')) CONTAINS toLower(kw) OR
    toLower(coalesce(n.path, '')) CONTAINS toLower(kw) OR
    toLower(coalesce(n.signature, '')) CONTAINS toLower(kw)
)
WITH n LIMIT $limit
OPTIONAL MATCH (n)-[r]-(m)
WHERE NOT m:Library
RETURN DISTINCT
    labels(n) AS n_labels, properties(n) AS n_props,
    type(r) AS r_type, properties(r) AS r_props,
    startNode(r).id AS r_source_id, labels(startNode(r)) AS r_source_labels,
    endNode(r).id AS r_target_id, labels(endNode(r)) AS r_target_labels,
    labels(m) AS m_labels, properties(m) AS m_props
"""

REUSABLE_FUNCTIONS_QUERY = """
MATCH (f:Function)
WHERE size($keywords) = 0 OR any(kw IN $keywords WHERE
    toLower(coalesce(f.name, '')) CONTAINS toLower(kw) OR
    toLower(coalesce(f.description, '')) CONTAINS toLower(kw) OR
    toLower(coalesce(f.signature, '')) CONTAINS toLower(kw)
)
OPTIONAL MATCH (f)-[:IMPLEMENTED_BY]->(file:File)
OPTIONAL MATCH (file)<-[:IMPLEMENTED_BY]-(other_fn:Function)
WHERE other_fn IS NULL OR other_fn.id = f.id
RETURN
    f.id AS id,
    coalesce(f.name, '') AS name,
    coalesce(f.signature, '') AS signature,
    coalesce(f.description, '') AS description,
    coalesce(f.language, 'python') AS language,
    coalesce(file.path, f.file_path, '') AS file_path,
    coalesce(f.run_id, '') AS run_id
ORDER BY f.name ASC
LIMIT $limit
"""

ARCHITECTURE_SNAPSHOT_QUERY = """
MATCH (s:Service)
OPTIONAL MATCH (s)-[:EXPOSES]->(ep:APIEndpoint)
OPTIONAL MATCH (s)-[:DEPENDS_ON]->(m:DatabaseModel)
OPTIONAL MATCH (s)-[:DEPENDS_ON]->(dep:Service)
RETURN
    properties(s) AS service,
    collect(DISTINCT properties(ep)) AS endpoints,
    collect(DISTINCT properties(m)) AS models,
    collect(DISTINCT dep.id) AS depends_on_services
ORDER BY coalesce(s.name, s.id) ASC
LIMIT $limit
"""

# --- Subgraph Visualization Queries ---

SUBGRAPH_BY_RUN_QUERY = """
MATCH (n)
WHERE $run_id IS NULL OR n.run_id = $run_id
WITH n LIMIT $limit
WITH collect(n) AS nodes
UNWIND nodes AS src
OPTIONAL MATCH (src)-[r]->(dst)
WHERE dst IN nodes
RETURN
    [node IN nodes | {labels: labels(node), props: properties(node)}] AS nodes,
    [rel IN collect(DISTINCT r) WHERE rel IS NOT NULL | {
        source_id: startNode(rel).id,
        source_labels: labels(startNode(rel)),
        target_id: endNode(rel).id,
        target_labels: labels(endNode(rel)),
        type: type(rel),
        props: properties(rel)
    }] AS edges
"""

# --- Traceability Queries ---

TRACEABILITY_MATRIX_QUERY = """
MATCH (req:Requirement)
WHERE $run_id IS NULL OR req.run_id = $run_id
OPTIONAL MATCH (us:UserStory)-[:DERIVED_FROM]->(req)
OPTIONAL MATCH (req)-[:IMPLEMENTED_BY]->(svc:Service)
OPTIONAL MATCH (svc)-[:EXPOSES]->(ep:APIEndpoint)
OPTIONAL MATCH (svc)-[:DEPENDS_ON]->(dbm:DatabaseModel)
OPTIONAL MATCH (ep)-[:IMPLEMENTED_BY]->(fn:Function)
OPTIONAL MATCH (tc:TestCase)-[:VERIFIES]->(req)
OPTIONAL MATCH (req)-[:DOCUMENTED_BY]->(doc:Document)
RETURN
    req.id AS requirement_id,
    coalesce(req.title, '') AS requirement_title,
    coalesce(req.status, 'open') AS requirement_status,
    collect(DISTINCT us.id) AS user_stories,
    collect(DISTINCT svc.id) AS services,
    collect(DISTINCT ep.id) AS endpoints,
    collect(DISTINCT dbm.id) AS database_models,
    collect(DISTINCT fn.id) AS functions,
    collect(DISTINCT tc.id) AS test_cases,
    [t IN collect(DISTINCT tc) WHERE toLower(coalesce(t.status, '')) IN ['pass', 'passed'] | t.id]
        AS passing_tests,
    collect(DISTINCT doc.id) AS documents
ORDER BY req.id ASC
"""

TRACEABILITY_COVERAGE_QUERY = """
MATCH (req:Requirement)
WHERE $run_id IS NULL OR req.run_id = $run_id
OPTIONAL MATCH (tc:TestCase)-[:VERIFIES]->(req)
WHERE toLower(coalesce(tc.status, '')) IN ['pass', 'passed']
WITH req, count(DISTINCT tc) AS passing_count
RETURN
    count(req) AS total_requirements,
    sum(CASE WHEN passing_count > 0 THEN 1 ELSE 0 END) AS verified_requirements,
    [r IN collect(CASE WHEN passing_count = 0 THEN req.id ELSE NULL END) WHERE r IS NOT NULL]
        AS unverified_ids
"""

# --- Impact Analysis Queries ---

AFFECTED_TESTS_QUERY = """
MATCH (root {id: $node_id})
MATCH (tc:TestCase)-[:VERIFIES]->(target)
WHERE target.id = root.id
   OR EXISTS { MATCH (root)-[:IMPLEMENTED_BY|EXPOSES|CALLS|DEPENDS_ON*1..4]-(target) }
RETURN DISTINCT
    tc.id AS id,
    coalesce(tc.name, tc.id) AS name,
    coalesce(tc.status, 'unknown') AS status,
    coalesce(tc.file_path, '') AS file_path
ORDER BY tc.id ASC
"""

# --- Stats & Cleanup Queries ---

NODE_COUNTS_QUERY = """
MATCH (n)
UNWIND labels(n) AS label
RETURN label, count(*) AS count
ORDER BY count DESC, label ASC
"""

RELATIONSHIP_COUNTS_QUERY = """
MATCH ()-[r]->()
RETURN type(r) AS type, count(*) AS count
ORDER BY count DESC, type ASC
"""

DELETE_RUN_SUBGRAPH_QUERY = """
MATCH (n {run_id: $run_id})
DETACH DELETE n
RETURN count(n) AS deleted_count
"""


# --- Safe Query Builders (allowlist-validated identifiers & integer bounds) ---


def build_upsert_node_query(label: str) -> str:
    """Build a parameterized MERGE query for a validated node label."""
    safe_label = validate_node_label(label)
    return (
        f"MERGE (n:{safe_label} {{id: $id}}) "
        "ON CREATE SET n.created_at = $now "
        "SET n += $props, n.id = $id, n.updated_at = $now "
        "RETURN labels(n) AS labels, properties(n) AS props"
    )


def build_get_node_query(label: str | None = None) -> str:
    """Build a parameterized lookup query for a single node by ID."""
    if label is not None:
        safe_label = validate_node_label(label)
        return (
            f"MATCH (n:{safe_label} {{id: $id}}) "
            "RETURN labels(n) AS labels, properties(n) AS props LIMIT 1"
        )
    return (
        "MATCH (n {id: $id}) "
        "RETURN labels(n) AS labels, properties(n) AS props LIMIT 1"
    )


def build_upsert_relationship_query(
    source_label: str,
    rel_type: str,
    target_label: str,
    *,
    merge_endpoints: bool = False,
) -> str:
    """Build a parameterized MERGE query for a validated relationship pattern."""
    safe_src = validate_node_label(source_label)
    safe_rel = validate_relationship_type(rel_type)
    safe_dst = validate_node_label(target_label)

    if merge_endpoints:
        return (
            f"MERGE (a:{safe_src} {{id: $source_id}}) "
            "ON CREATE SET a.created_at = $now "
            f"MERGE (b:{safe_dst} {{id: $target_id}}) "
            "ON CREATE SET b.created_at = $now "
            f"MERGE (a)-[r:{safe_rel}]->(b) "
            "ON CREATE SET r.created_at = $now "
            "SET r += $props, r.updated_at = $now "
            "RETURN startNode(r).id AS source_id, labels(startNode(r)) AS source_labels, "
            "endNode(r).id AS target_id, labels(endNode(r)) AS target_labels, "
            "type(r) AS type, properties(r) AS props"
        )

    return (
        f"MATCH (a:{safe_src} {{id: $source_id}}) "
        f"MATCH (b:{safe_dst} {{id: $target_id}}) "
        f"MERGE (a)-[r:{safe_rel}]->(b) "
        "ON CREATE SET r.created_at = $now "
        "SET r += $props, r.updated_at = $now "
        "RETURN startNode(r).id AS source_id, labels(startNode(r)) AS source_labels, "
        "endNode(r).id AS target_id, labels(endNode(r)) AS target_labels, "
        "type(r) AS type, properties(r) AS props"
    )


def build_impact_analysis_query(max_depth: int = 6) -> str:
    """Build an impact analysis traversal query with a clamped integer hop bound.

    Avoids traversing *through* shared Library, Requirement, or Document nodes so
    unrelated features do not produce false-positive impact noise.
    """
    safe_depth = max(1, min(int(max_depth), 10))
    return (
        "MATCH (root {id: $root_id}) "
        f"MATCH path = (root)-[*1..{safe_depth}]-(affected) "
        "WHERE affected.id <> root.id "
        "AND NOT affected:Library "
        "AND NONE(mid IN nodes(path)[1..-1] WHERE mid:Library OR mid:Requirement OR mid:Document) "
        "RETURN DISTINCT labels(root) AS root_labels, "
        "labels(affected) AS labels, properties(affected) AS props"
    )
