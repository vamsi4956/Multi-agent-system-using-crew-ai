"""CLI script to verify Phase 2 ChromaDB indexing and semantic retrieval.

Usage:
    python -m rag.seed_demo
    python -m rag.seed_demo --reset
"""

from __future__ import annotations

import argparse
import json

from app.logging_config import configure_logging
from rag import RAGService

DEMO_RUN_ID = "phase2-demo"

SAMPLE_REQUIREMENTS = """
# Feature: E-Commerce Checkout System

Customers must be able to pay for their shopping cart using either credit/debit card
or UPI (Unified Payments Interface). Upon successful payment authorization, inventory
quantities for every purchased SKU must be deducted atomically to prevent overselling.

After inventory deduction succeeds, the system generates an itemized PDF/HTML invoice
and emails it to the customer's registered email address. Failed payments must leave
inventory untouched and return a clear error response.
""".strip()

SAMPLE_CODE = '''
"""Checkout service coordinating payments, inventory, and invoices."""

from decimal import Decimal


def charge_payment(method: str, amount: Decimal, reference: str) -> dict:
    """Authorize a card or UPI payment and return a transaction receipt."""
    if method not in {"card", "upi"}:
        raise ValueError(f"Unsupported payment method: {method}")
    return {"status": "authorized", "method": method, "amount": str(amount), "ref": reference}


def deduct_inventory(sku_quantities: dict[str, int]) -> bool:
    """Atomically decrement stock levels for each SKU in an order."""
    if any(qty <= 0 for qty in sku_quantities.values()):
        raise ValueError("Quantities must be positive")
    return True


def send_invoice_email(recipient: str, order_id: str, total: Decimal) -> bool:
    """Dispatch an itemized order invoice email to the buyer."""
    return bool(recipient and order_id and total >= 0)
'''.strip()

SAMPLE_DOC = """
# Checkout API Guide

## POST /api/v1/checkout
Accepts `items`, `payment_method` (`card` or `upi`), and `customer_email`.
Returns `201 Created` with `order_id`, `transaction_ref`, and `invoice_status`.
Returns `402 Payment Required` when payment authorization fails.
Returns `409 Conflict` when requested inventory is insufficient.
""".strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed and test Phase 2 ChromaDB RAG layer.")
    parser.add_argument("--reset", action="store_true", help="Remove Phase 2 demo chunks only.")
    args = parser.parse_args()

    configure_logging()
    rag = RAGService()

    health = rag.health_check()
    print("ChromaDB health:", json.dumps(health, indent=2))
    if health["status"] != "ok":
        raise SystemExit(1)

    if args.reset:
        deleted = rag.delete_by_run_id(DEMO_RUN_ID)
        print("Deleted chunks:", json.dumps(deleted, indent=2))
        return

    req_chunks = rag.index_text(
        "requirements",
        SAMPLE_REQUIREMENTS,
        source="specs/checkout_requirements.md",
        doc_type="requirement",
        run_id=DEMO_RUN_ID,
    )
    code_chunks = rag.index_code_file(
        "services/checkout_service.py",
        SAMPLE_CODE,
        language="python",
        run_id=DEMO_RUN_ID,
    )
    doc_chunks = rag.index_text(
        "docs",
        SAMPLE_DOC,
        source="docs/checkout_api.md",
        doc_type="api_doc",
        run_id=DEMO_RUN_ID,
    )

    print(
        "Indexed chunks:",
        json.dumps(
            {"requirements": req_chunks, "code": code_chunks, "docs": doc_chunks},
            indent=2,
        ),
    )
    print("\nCollection stats:", json.dumps(rag.get_stats(), indent=2))

    queries = [
        "UPI payment authorization and stock deduction",
        "how is the order invoice emailed to the customer?",
    ]
    for query in queries:
        hits = rag.retrieve(query, n_results=3)
        print(f"\n=== Query: {query} ===")
        print(rag.format_context(hits))


if __name__ == "__main__":
    main()
