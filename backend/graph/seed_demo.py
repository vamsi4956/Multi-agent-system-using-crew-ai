"""CLI script to initialize the Neo4j schema and verify Phase 1 with a checkout sample.

Usage:
    python -m graph.seed_demo
    python -m graph.seed_demo --reset
"""

from __future__ import annotations

import argparse
import json

from app.logging_config import configure_logging
from graph import (
    GraphNode,
    KnowledgeGraphService,
    NodeLabel,
    RelationshipType,
)

DEMO_RUN_ID = "phase1-demo"


def seed_checkout_sample(kg: KnowledgeGraphService) -> None:
    """Insert a minimal e-commerce checkout traceability chain into Neo4j."""
    nodes = [
        GraphNode(
            id="REQ-CHECKOUT-001",
            label=NodeLabel.REQUIREMENT,
            properties={
                "title": "Accept card and UPI payments during checkout",
                "description": "Process card and UPI payments, deduct inventory, and email invoice.",
                "status": "approved",
                "run_id": DEMO_RUN_ID,
            },
        ),
        GraphNode(
            id="US-CHECKOUT-001",
            label=NodeLabel.USER_STORY,
            properties={
                "title": "Customer pays with card or UPI",
                "description": "As a customer, I want to pay using card or UPI so I receive an invoice.",
                "run_id": DEMO_RUN_ID,
            },
        ),
        GraphNode(
            id="SVC-CHECKOUT",
            label=NodeLabel.SERVICE,
            properties={
                "name": "CheckoutService",
                "description": "Coordinates payment, inventory deduction, and invoice dispatch.",
                "run_id": DEMO_RUN_ID,
            },
        ),
        GraphNode(
            id="EP-POST-CHECKOUT",
            label=NodeLabel.API_ENDPOINT,
            properties={
                "method": "POST",
                "path": "/api/v1/checkout",
                "description": "Execute order checkout with card or UPI payment.",
                "run_id": DEMO_RUN_ID,
            },
        ),
        GraphNode(
            id="DBM-ORDER",
            label=NodeLabel.DATABASE_MODEL,
            properties={
                "name": "Order",
                "description": "Stores order total, payment method, status, and invoice metadata.",
                "run_id": DEMO_RUN_ID,
            },
        ),
        GraphNode(
            id="FN-PROCESS-CHECKOUT",
            label=NodeLabel.FUNCTION,
            properties={
                "name": "process_checkout",
                "signature": "async def process_checkout(payload: CheckoutRequest) -> CheckoutResponse",
                "description": "Validates cart, charges card/UPI, deducts stock, queues invoice email.",
                "language": "python",
                "file_path": "services/checkout_service.py",
                "run_id": DEMO_RUN_ID,
            },
        ),
        GraphNode(
            id="FN-DEDUCT-INVENTORY",
            label=NodeLabel.FUNCTION,
            properties={
                "name": "deduct_inventory",
                "signature": "def deduct_inventory(items: list[CartItem]) -> bool",
                "description": "Atomically reduces SKU inventory counts.",
                "language": "python",
                "file_path": "services/inventory_service.py",
                "run_id": DEMO_RUN_ID,
            },
        ),
        GraphNode(
            id="FILE-CHECKOUT-SVC",
            label=NodeLabel.FILE,
            properties={
                "path": "services/checkout_service.py",
                "language": "python",
                "run_id": DEMO_RUN_ID,
            },
        ),
        GraphNode(
            id="LIB-FASTAPI",
            label=NodeLabel.LIBRARY,
            properties={"name": "fastapi", "version": ">=0.115.0", "run_id": DEMO_RUN_ID},
        ),
        GraphNode(
            id="TC-CHECKOUT-001",
            label=NodeLabel.TEST_CASE,
            properties={
                "name": "test_checkout_card_payment_and_invoice",
                "status": "passed",
                "file_path": "tests/test_checkout.py",
                "run_id": DEMO_RUN_ID,
            },
        ),
        GraphNode(
            id="DOC-API-CHECKOUT",
            label=NodeLabel.DOCUMENT,
            properties={
                "title": "Checkout API Reference",
                "path": "docs/API.md",
                "run_id": DEMO_RUN_ID,
            },
        ),
    ]
    kg.upsert_nodes(nodes)

    edges = [
        (NodeLabel.USER_STORY, "US-CHECKOUT-001", RelationshipType.DERIVED_FROM, NodeLabel.REQUIREMENT, "REQ-CHECKOUT-001"),
        (NodeLabel.REQUIREMENT, "REQ-CHECKOUT-001", RelationshipType.IMPLEMENTED_BY, NodeLabel.SERVICE, "SVC-CHECKOUT"),
        (NodeLabel.SERVICE, "SVC-CHECKOUT", RelationshipType.EXPOSES, NodeLabel.API_ENDPOINT, "EP-POST-CHECKOUT"),
        (NodeLabel.SERVICE, "SVC-CHECKOUT", RelationshipType.DEPENDS_ON, NodeLabel.DATABASE_MODEL, "DBM-ORDER"),
        (NodeLabel.API_ENDPOINT, "EP-POST-CHECKOUT", RelationshipType.IMPLEMENTED_BY, NodeLabel.FUNCTION, "FN-PROCESS-CHECKOUT"),
        (NodeLabel.FUNCTION, "FN-PROCESS-CHECKOUT", RelationshipType.CALLS, NodeLabel.FUNCTION, "FN-DEDUCT-INVENTORY"),
        (NodeLabel.FUNCTION, "FN-PROCESS-CHECKOUT", RelationshipType.IMPLEMENTED_BY, NodeLabel.FILE, "FILE-CHECKOUT-SVC"),
        (NodeLabel.FILE, "FILE-CHECKOUT-SVC", RelationshipType.IMPORTS, NodeLabel.LIBRARY, "LIB-FASTAPI"),
        (NodeLabel.TEST_CASE, "TC-CHECKOUT-001", RelationshipType.VERIFIES, NodeLabel.REQUIREMENT, "REQ-CHECKOUT-001"),
        (NodeLabel.TEST_CASE, "TC-CHECKOUT-001", RelationshipType.VERIFIES, NodeLabel.API_ENDPOINT, "EP-POST-CHECKOUT"),
        (NodeLabel.REQUIREMENT, "REQ-CHECKOUT-001", RelationshipType.DOCUMENTED_BY, NodeLabel.DOCUMENT, "DOC-API-CHECKOUT"),
    ]
    for src_label, src_id, rel_type, dst_label, dst_id in edges:
        kg.upsert_relationship(src_label, src_id, rel_type, dst_label, dst_id)


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize Neo4j schema and seed Phase 1 demo.")
    parser.add_argument("--reset", action="store_true", help="Delete the Phase 1 demo subgraph only.")
    args = parser.parse_args()

    configure_logging()
    with KnowledgeGraphService() as kg:
        health = kg.health_check()
        print("Health check:", json.dumps(health, indent=2))
        if health["status"] != "ok":
            raise SystemExit(1)

        if args.reset:
            deleted = kg.delete_run_subgraph(DEMO_RUN_ID)
            print(f"Deleted {deleted} nodes from run '{DEMO_RUN_ID}'.")
            return

        schema_info = kg.initialize_schema()
        print("Schema initialized:", json.dumps(schema_info, indent=2))

        seed_checkout_sample(kg)
        print("\nGraph stats:", json.dumps(kg.get_stats().model_dump(), indent=2))
        print(
            "\nTraceability coverage:",
            json.dumps(kg.get_traceability_coverage(run_id=DEMO_RUN_ID), indent=2),
        )
        print(
            "\nImpact analysis for REQ-CHECKOUT-001:",
            json.dumps(kg.analyze_impact("REQ-CHECKOUT-001").model_dump(), indent=2),
        )


if __name__ == "__main__":
    main()
