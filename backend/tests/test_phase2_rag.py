"""Unit tests (and optional live ChromaDB test) for Phase 2 RAG layer."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from app.config import Settings
from rag.chunking import chunk_code, chunk_text, make_chunk_id, sanitize_metadata
from rag.embeddings import build_embedding_function
from rag.service import RAGService


class _FakeCollection:
    """In-memory stand-in for a ChromaDB collection with simple token-overlap scoring."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._items: dict[str, tuple[str, dict[str, Any]]] = {}

    def count(self) -> int:
        return len(self._items)

    def upsert(
        self,
        *,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict[str, Any]],
    ) -> None:
        for cid, doc, meta in zip(ids, documents, metadatas, strict=True):
            self._items[cid] = (doc, dict(meta))

    def query(
        self,
        *,
        query_texts: list[str],
        n_results: int,
        where: dict[str, Any] | None = None,
    ) -> dict[str, list[list[Any]]]:
        q_tokens = set(query_texts[0].lower().split())
        scored: list[tuple[float, str, str, dict[str, Any]]] = []
        for cid, (doc, meta) in self._items.items():
            if where and any(meta.get(k) != v for k, v in where.items()):
                continue
            d_tokens = set(doc.lower().split())
            overlap = len(q_tokens & d_tokens)
            distance = 1.0 - (overlap / max(len(q_tokens), 1))
            scored.append((distance, cid, doc, meta))

        scored.sort(key=lambda item: item[0])
        top = scored[:n_results]
        return {
            "ids": [[item[1] for item in top]],
            "documents": [[item[2] for item in top]],
            "metadatas": [[item[3] for item in top]],
            "distances": [[item[0] for item in top]],
        }

    def delete(self, *, where: dict[str, Any]) -> None:
        to_remove = [
            cid
            for cid, (_doc, meta) in self._items.items()
            if all(meta.get(k) == v for k, v in where.items())
        ]
        for cid in to_remove:
            del self._items[cid]


class _FakeChromaClient:
    def __init__(self) -> None:
        self._cols: dict[str, _FakeCollection] = {}

    def heartbeat(self) -> int:
        return 123456789

    def get_or_create_collection(self, *, name: str, **_kwargs: Any) -> _FakeCollection:
        if name not in self._cols:
            self._cols[name] = _FakeCollection(name)
        return self._cols[name]


# --- Chunking & Metadata Tests ---


def test_chunk_text_preserves_paragraphs_and_deterministic_ids() -> None:
    text = ("Paragraph one about card payments. " * 10) + "\n\n" + (
        "Paragraph two about UPI inventory deduction. " * 10
    )
    chunks_a = chunk_text(text, source="spec.md", doc_type="requirement", chunk_size=260, overlap=40)
    chunks_b = chunk_text(text, source="spec.md", doc_type="requirement", chunk_size=260, overlap=40)

    assert len(chunks_a) >= 2
    assert [c.chunk_id for c in chunks_a] == [c.chunk_id for c in chunks_b]
    assert chunks_a[0].metadata["source"] == "spec.md"
    assert chunks_a[0].metadata["total_chunks"] == len(chunks_a)


def test_chunk_code_splits_python_by_ast_symbols() -> None:
    source = (
        "import os\n\n"
        "def charge_card(amount: float) -> bool:\n    return amount > 0\n\n"
        "class InvoiceSender:\n    def send(self, email: str) -> bool:\n        return bool(email)\n"
    )
    chunks = chunk_code(source, file_path="payments.py", language="python")
    symbols = [c.metadata["symbol"] for c in chunks]
    assert "charge_card" in symbols
    assert "InvoiceSender" in symbols
    assert all(c.metadata["doc_type"] == "code" for c in chunks)


def test_chunk_code_falls_back_on_invalid_python_syntax() -> None:
    broken = "def incomplete(:\n    pass\n"
    chunks = chunk_code(broken, file_path="broken.py", language="python")
    assert len(chunks) == 1
    assert chunks[0].metadata["source"] == "broken.py"


def test_sanitize_metadata_and_chunk_id() -> None:
    clean = sanitize_metadata({"ok": "yes", "count": 2, "none_val": None, "nested": {"a": 1}})
    assert clean == {"ok": "yes", "count": 2, "nested": "{'a': 1}"}
    assert make_chunk_id("a.py", 0, "hello") != make_chunk_id("a.py", 1, "hello")


def test_embedding_provider_validation() -> None:
    with pytest.raises(ValueError, match="Unsupported EMBEDDING_PROVIDER"):
        build_embedding_function(Settings.model_construct(embedding_provider="openai"))


# --- RAGService Unit Tests ---


def test_rag_index_retrieve_format_and_cleanup() -> None:
    rag = RAGService(client=_FakeChromaClient(), embedding_function=object())
    assert rag.health_check()["status"] == "ok"

    # Empty collection returns empty list safely.
    assert rag.retrieve("checkout") == []

    rag.index_artifact(
        "run-1",
        "requirement",
        "specs/checkout.md",
        "Accept card and UPI payments and email invoice.",
    )
    rag.index_artifact(
        "run-1",
        "code",
        "services/inventory.py",
        "def deduct_inventory(sku: str, qty: int) -> bool:\n    return qty > 0\n",
    )
    rag.index_artifact(
        "run-2",
        "doc",
        "docs/readme.md",
        "Unrelated deployment instructions for Kubernetes clusters.",
    )

    stats = rag.get_stats()
    assert stats["total_chunks"] == 3

    hits = rag.retrieve("UPI payments invoice", n_results=2)
    assert len(hits) == 2
    assert hits[0].metadata["source"] == "specs/checkout.md"
    assert hits[0].score > hits[1].score

    context = rag.format_context(hits)
    assert "[specs/checkout.md |" in context

    deleted = rag.delete_by_run_id("run-1")
    assert deleted["requirements"] == 1
    assert deleted["code"] == 1
    assert rag.get_stats()["total_chunks"] == 1


def test_rag_index_directory_skips_ignored_dirs(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "api.md").write_text("Checkout API endpoint documentation.", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "ignored.js").write_text("console.log('skip');", encoding="utf-8")
    (tmp_path / "service.py").write_text("def run():\n    return 42\n", encoding="utf-8")

    rag = RAGService(client=_FakeChromaClient(), embedding_function=object())
    result = rag.index_directory(tmp_path, run_id="dir-test")

    assert result["files_indexed"] == 2
    assert result["chunks_indexed"] >= 2


@pytest.mark.skipif(
    os.getenv("CHROMA_INTEGRATION_TESTS") != "1",
    reason="Set CHROMA_INTEGRATION_TESTS=1 with running ChromaDB to execute live test.",
)
def test_live_chromadb_roundtrip() -> None:
    run_id = "pytest-phase2-live"
    rag = RAGService()
    assert rag.health_check()["status"] == "ok"
    try:
        rag.index_text(
            "requirements",
            "Customers pay with UPI or card and receive an invoice email.",
            source="live_spec.md",
            doc_type="requirement",
            run_id=run_id,
        )
        hits = rag.retrieve("UPI payment invoice", collection_key="requirements", n_results=1)
        assert len(hits) == 1
        assert hits[0].metadata["source"] == "live_spec.md"
    finally:
        rag.delete_by_run_id(run_id)
