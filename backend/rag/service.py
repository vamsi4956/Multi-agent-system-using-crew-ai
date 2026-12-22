"""ChromaDB-backed Retrieval-Augmented Generation (RAG) indexing and retrieval service."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

import chromadb
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from rag.chunking import DocumentChunk, chunk_code, chunk_text
from rag.embeddings import build_embedding_function

logger = logging.getLogger(__name__)

CollectionKey = Literal["requirements", "code", "docs"]
COLLECTION_KEYS: tuple[CollectionKey, ...] = ("requirements", "code", "docs")

IGNORED_DIRS: frozenset[str] = frozenset(
    {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "build"}
)
DEFAULT_TEXT_EXTENSIONS: frozenset[str] = frozenset(
    {".md", ".txt", ".rst", ".yaml", ".yml", ".json", ".feature"}
)
EXTENSION_TO_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".sql": "sql",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".sh": "bash",
    ".dockerfile": "dockerfile",
}


class RAGError(RuntimeError):
    """Raised when a ChromaDB indexing or retrieval operation fails."""


class RetrievedChunk(BaseModel):
    """Single retrieved chunk returned from semantic search."""

    chunk_id: str
    collection: str
    text: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    distance: float = 0.0
    score: float = 0.0


def _distance_to_score(distance: float) -> float:
    """Map any non-negative Chroma distance metric to a (0, 1] similarity score."""
    return round(1.0 / (1.0 + max(float(distance), 0.0)), 4)


def _infer_collection_for_artifact(artifact_type: str, path: str) -> CollectionKey:
    kind = artifact_type.lower()
    suffix = Path(path).suffix.lower()
    if kind in {"requirement", "requirements", "user_story", "spec", "acceptance"}:
        return "requirements"
    if kind in {"code", "source", "test", "contract", "schema"} or suffix in {
        ".py",
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".sql",
    }:
        return "code"
    return "docs"


class RAGService:
    """Manages namespaced ChromaDB collections for requirements, code, and documentation."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client: Any | None = None,
        embedding_function: Any | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.prefix = self.settings.chroma_collection_prefix.strip() or "mas_kg"
        self._client = client
        self._embedding_function = embedding_function
        self._collections: dict[CollectionKey, Any] = {}

    @property
    def client(self) -> Any:
        """Lazily initialize the ChromaDB client based on CHROMA_MODE."""
        if self._client is None:
            if self.settings.chroma_mode == "http":
                self._client = chromadb.HttpClient(
                    host=self.settings.chroma_host,
                    port=self.settings.chroma_port,
                )
            else:
                self.settings.chroma_persist_path.mkdir(parents=True, exist_ok=True)
                self._client = chromadb.PersistentClient(
                    path=str(self.settings.chroma_persist_path)
                )
        return self._client

    @property
    def embedding_function(self) -> Any:
        """Lazily initialize the configured embedding function."""
        if self._embedding_function is None:
            self._embedding_function = build_embedding_function(self.settings)
        return self._embedding_function

    def collection_name(self, key: CollectionKey) -> str:
        """Return the fully qualified ChromaDB collection name."""
        if key not in COLLECTION_KEYS:
            raise ValueError(f"Invalid collection key '{key}'. Allowed: {COLLECTION_KEYS}")
        return f"{self.prefix}_{key}"

    def get_collection(self, key: CollectionKey) -> Any:
        """Get or create a namespaced ChromaDB collection."""
        if key not in self._collections:
            self._collections[key] = self.client.get_or_create_collection(
                name=self.collection_name(key),
                embedding_function=self.embedding_function,
                metadata={"domain": key, "hnsw:space": "cosine"},
            )
        return self._collections[key]

    def health_check(self) -> dict[str, Any]:
        """Verify connectivity to ChromaDB via heartbeat."""
        try:
            heartbeat = self.client.heartbeat()
            return {
                "status": "ok",
                "mode": self.settings.chroma_mode,
                "heartbeat": heartbeat,
            }
        except Exception as exc:
            logger.warning("ChromaDB health check failed: %s", exc)
            return {
                "status": "error",
                "mode": self.settings.chroma_mode,
                "error": str(exc),
            }

    # --- Indexing ---

    def _upsert_chunks(self, key: CollectionKey, chunks: Sequence[DocumentChunk]) -> int:
        if not chunks:
            return 0
        try:
            collection = self.get_collection(key)
            collection.upsert(
                ids=[c.chunk_id for c in chunks],
                documents=[c.text for c in chunks],
                metadatas=[c.metadata for c in chunks],
            )
            return len(chunks)
        except Exception as exc:
            raise RAGError(f"Failed to index {len(chunks)} chunks into '{key}': {exc}") from exc

    def index_text(
        self,
        collection_key: CollectionKey,
        text: str,
        *,
        source: str,
        doc_type: str = "document",
        run_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        chunk_size: int = 1000,
        overlap: int = 150,
    ) -> int:
        """Chunk and upsert prose/spec/markdown text into the specified collection."""
        extra = dict(metadata or {})
        if run_id:
            extra["run_id"] = run_id
        chunks = chunk_text(
            text,
            source=source,
            doc_type=doc_type,
            chunk_size=chunk_size,
            overlap=overlap,
            extra_metadata=extra,
        )
        return self._upsert_chunks(collection_key, chunks)

    def index_code_file(
        self,
        file_path: str,
        code: str,
        *,
        language: str | None = None,
        run_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        chunk_size: int = 1200,
        overlap: int = 120,
    ) -> int:
        """Chunk (AST-aware for Python) and upsert source code into the code collection."""
        resolved_lang = language or EXTENSION_TO_LANGUAGE.get(Path(file_path).suffix.lower(), "text")
        extra = dict(metadata or {})
        if run_id:
            extra["run_id"] = run_id
        chunks = chunk_code(
            code,
            file_path=file_path,
            language=resolved_lang,
            chunk_size=chunk_size,
            overlap=overlap,
            extra_metadata=extra,
        )
        return self._upsert_chunks("code", chunks)

    def index_artifact(
        self,
        run_id: str,
        artifact_type: str,
        path: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> int:
        """Automatically route and index a generated run artifact into ChromaDB."""
        key = _infer_collection_for_artifact(artifact_type, path)
        extra = {"artifact_type": artifact_type, **(metadata or {})}
        if key == "code":
            return self.index_code_file(path, content, run_id=run_id, metadata=extra)
        return self.index_text(
            key,
            content,
            source=path,
            doc_type=artifact_type,
            run_id=run_id,
            metadata=extra,
        )

    def index_directory(
        self,
        directory_path: str | Path,
        *,
        collection_key: CollectionKey | None = None,
        extensions: frozenset[str] | None = None,
        run_id: str | None = None,
    ) -> dict[str, int]:
        """Recursively index text/code files under a directory."""
        root = Path(directory_path).expanduser().resolve()
        if not root.is_dir():
            raise RAGError(f"Directory not found for indexing: {root}")

        allowed_ext = extensions or (DEFAULT_TEXT_EXTENSIONS | frozenset(EXTENSION_TO_LANGUAGE))
        files_indexed = 0
        chunks_indexed = 0

        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            if any(part in IGNORED_DIRS for part in path.parts):
                continue
            suffix = path.suffix.lower()
            if suffix not in allowed_ext:
                continue

            try:
                content = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue

            rel_path = str(path.relative_to(root)).replace("\\", "/")
            if collection_key == "code" or (collection_key is None and suffix in EXTENSION_TO_LANGUAGE):
                count = self.index_code_file(rel_path, content, run_id=run_id)
            else:
                target_key: CollectionKey = collection_key or "docs"
                count = self.index_text(target_key, content, source=rel_path, run_id=run_id)

            if count > 0:
                files_indexed += 1
                chunks_indexed += count

        return {"files_indexed": files_indexed, "chunks_indexed": chunks_indexed}

    # --- Retrieval ---

    def retrieve(
        self,
        query: str,
        *,
        collection_key: CollectionKey | None = None,
        n_results: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[RetrievedChunk]:
        """Run semantic similarity search over one collection or all collections."""
        clean_query = query.strip()
        if not clean_query:
            return []

        target_keys: tuple[CollectionKey, ...] = (
            (collection_key,) if collection_key is not None else COLLECTION_KEYS
        )
        top_k = max(1, min(int(n_results), 50))
        results: list[RetrievedChunk] = []

        for key in target_keys:
            try:
                collection = self.get_collection(key)
                count = int(collection.count())
                if count == 0:
                    continue
                k = min(top_k, count)
                query_kwargs: dict[str, Any] = {
                    "query_texts": [clean_query],
                    "n_results": k,
                }
                if where:
                    query_kwargs["where"] = where

                raw = collection.query(**query_kwargs)
            except Exception as exc:
                raise RAGError(f"Retrieval failed in collection '{key}': {exc}") from exc

            ids = (raw.get("ids") or [[]])[0]
            docs = (raw.get("documents") or [[]])[0]
            metas = (raw.get("metadatas") or [[]])[0]
            dists = (raw.get("distances") or [[]])[0]

            for idx, chunk_id in enumerate(ids):
                distance = float(dists[idx]) if idx < len(dists) else 0.0
                results.append(
                    RetrievedChunk(
                        chunk_id=str(chunk_id),
                        collection=key,
                        text=docs[idx] if idx < len(docs) else "",
                        metadata=dict(metas[idx] or {}) if idx < len(metas) else {},
                        distance=distance,
                        score=_distance_to_score(distance),
                    )
                )

        results.sort(key=lambda item: item.score, reverse=True)
        return results[:top_k]

    @staticmethod
    def format_context(chunks: Sequence[RetrievedChunk], max_chars: int = 4000) -> str:
        """Format retrieved chunks into a compact, source-cited block for LLM prompts."""
        if not chunks:
            return "No relevant RAG context found."

        parts: list[str] = []
        used = 0
        for chunk in chunks:
            source = chunk.metadata.get("source", "unknown")
            doc_type = chunk.metadata.get("doc_type", chunk.collection)
            header = f"[{source} | {doc_type} | score={chunk.score:.2f}]"
            block = f"{header}\n{chunk.text.strip()}"
            if used + len(block) > max_chars and parts:
                break
            parts.append(block)
            used += len(block) + 2

        return "\n\n---\n\n".join(parts)

    # --- Maintenance & Stats ---

    def get_stats(self) -> dict[str, Any]:
        """Return chunk counts across all managed ChromaDB collections."""
        counts: dict[str, int] = {}
        for key in COLLECTION_KEYS:
            counts[key] = int(self.get_collection(key).count())
        return {
            "prefix": self.prefix,
            "collections": counts,
            "total_chunks": sum(counts.values()),
        }

    def delete_by_run_id(self, run_id: str) -> dict[str, int]:
        """Delete chunks tagged with the given run_id across all collections."""
        if not run_id or not run_id.strip():
            raise ValueError("run_id must be a non-empty string.")
        deleted: dict[str, int] = {}
        for key in COLLECTION_KEYS:
            collection = self.get_collection(key)
            before = int(collection.count())
            if before > 0:
                collection.delete(where={"run_id": run_id.strip()})
            after = int(collection.count())
            deleted[key] = max(0, before - after)
        return deleted
