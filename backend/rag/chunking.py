"""Content-aware text and source code chunking helpers for RAG indexing."""

from __future__ import annotations

import ast
import hashlib
from typing import Any

from pydantic import BaseModel, Field

MetadataValue = str | int | float | bool


class DocumentChunk(BaseModel):
    """A single indexable chunk with deterministic ID and Chroma-safe metadata."""

    chunk_id: str
    text: str
    metadata: dict[str, MetadataValue] = Field(default_factory=dict)


def sanitize_metadata(metadata: dict[str, Any] | None) -> dict[str, MetadataValue]:
    """Coerce metadata values to ChromaDB-compatible scalar types (no None/dicts/lists)."""
    if not metadata:
        return {}
    clean: dict[str, MetadataValue] = {}
    for key, value in metadata.items():
        if value is None:
            continue
        if isinstance(value, (bool, int, float, str)):
            clean[str(key)] = value
        else:
            clean[str(key)] = str(value)
    return clean


def make_chunk_id(source: str, index: int, content: str) -> str:
    """Generate a deterministic SHA-256 ID so re-indexing updates cleanly."""
    digest = hashlib.sha256(f"{source}|{index}|{content}".encode()).hexdigest()[:16]
    return f"chk-{digest}"


def chunk_text(
    text: str,
    *,
    source: str,
    doc_type: str = "document",
    chunk_size: int = 1000,
    overlap: int = 150,
    extra_metadata: dict[str, Any] | None = None,
) -> list[DocumentChunk]:
    """Split prose/markdown into overlapping paragraph-aware chunks."""
    normalized = text.strip()
    if not normalized:
        return []

    safe_size = max(100, int(chunk_size))
    safe_overlap = max(0, min(int(overlap), safe_size // 2))

    # Split on blank lines first to preserve paragraph and section boundaries.
    paragraphs = [p.strip() for p in normalized.split("\n\n") if p.strip()]
    raw_chunks: list[str] = []
    current = ""

    for para in paragraphs:
        candidate = f"{current}\n\n{para}" if current else para
        if len(candidate) <= safe_size:
            current = candidate
            continue

        if current:
            raw_chunks.append(current)
            tail = current[-safe_overlap:] if safe_overlap > 0 else ""
            current = f"{tail}\n\n{para}".strip() if tail else para
        else:
            current = para

        # Hard-split an oversized single paragraph with sliding window overlap.
        while len(current) > safe_size:
            raw_chunks.append(current[:safe_size].strip())
            step = safe_size - safe_overlap
            current = current[step:].strip()

    if current:
        raw_chunks.append(current)

    base_meta = sanitize_metadata(extra_metadata)
    return [
        DocumentChunk(
            chunk_id=make_chunk_id(source, idx, chunk),
            text=chunk,
            metadata={
                **base_meta,
                "source": source,
                "doc_type": doc_type,
                "chunk_index": idx,
                "total_chunks": len(raw_chunks),
            },
        )
        for idx, chunk in enumerate(raw_chunks)
    ]


def _extract_python_blocks(code: str) -> list[tuple[str, str]] | None:
    """Split valid Python source into top-level module/class/function blocks using AST."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None

    lines = code.splitlines()
    blocks: list[tuple[str, str]] = []
    cursor = 1

    for node in tree.body:
        start = getattr(node, "lineno", cursor)
        end = getattr(node, "end_lineno", start)

        # Capture leading imports/comments before the current symbol.
        if start > cursor:
            preamble = "\n".join(lines[cursor - 1 : start - 1]).strip()
            if preamble:
                blocks.append(("module", preamble))

        symbol_name = getattr(node, "name", type(node).__name__.lower())
        snippet = "\n".join(lines[start - 1 : end]).strip()
        if snippet:
            blocks.append((symbol_name, snippet))
        cursor = end + 1

    if cursor <= len(lines):
        trailing = "\n".join(lines[cursor - 1 :]).strip()
        if trailing:
            blocks.append(("module", trailing))

    return blocks or None


def chunk_code(
    code: str,
    *,
    file_path: str,
    language: str = "python",
    chunk_size: int = 1200,
    overlap: int = 120,
    extra_metadata: dict[str, Any] | None = None,
) -> list[DocumentChunk]:
    """Split source code by AST symbols (Python) or overlapping text windows."""
    normalized = code.strip()
    if not normalized:
        return []

    base_meta = sanitize_metadata(extra_metadata)
    if language.lower() in {"python", "py"}:
        blocks = _extract_python_blocks(normalized)
        if blocks:
            chunks: list[DocumentChunk] = []
            for idx, (symbol, snippet) in enumerate(blocks):
                if len(snippet) <= chunk_size:
                    chunks.append(
                        DocumentChunk(
                            chunk_id=make_chunk_id(file_path, len(chunks), snippet),
                            text=snippet,
                            metadata={
                                **base_meta,
                                "source": file_path,
                                "doc_type": "code",
                                "language": "python",
                                "symbol": symbol,
                                "chunk_index": idx,
                            },
                        )
                    )
                else:
                    sub_chunks = chunk_text(
                        snippet,
                        source=file_path,
                        doc_type="code",
                        chunk_size=chunk_size,
                        overlap=overlap,
                        extra_metadata={**base_meta, "language": "python", "symbol": symbol},
                    )
                    chunks.extend(sub_chunks)

            total = len(chunks)
            for idx, chunk in enumerate(chunks):
                chunk.metadata["chunk_index"] = idx
                chunk.metadata["total_chunks"] = total
            return chunks

    return chunk_text(
        normalized,
        source=file_path,
        doc_type="code",
        chunk_size=chunk_size,
        overlap=overlap,
        extra_metadata={**base_meta, "language": language},
    )
