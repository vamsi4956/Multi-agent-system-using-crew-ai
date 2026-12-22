"""Pydantic request and response schemas for the Phase 5 REST API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class CreateRunRequest(BaseModel):
    """Payload to submit a new natural-language feature request."""

    prompt: str = Field(
        ...,
        min_length=5,
        max_length=8000,
        examples=[
            "Build an e-commerce checkout system that accepts card and UPI payments, "
            "deducts inventory, and emails an invoice."
        ],
    )
    project_name: str = Field(default="generated-service", min_length=1, max_length=120)
    target_language: str = Field(default="python", min_length=1, max_length=40)
    target_framework: str = Field(default="fastapi", min_length=1, max_length=40)
    max_retries: int | None = Field(default=None, ge=1, le=10)


class CreateRunResponse(BaseModel):
    """Response returned immediately when a run is queued."""

    run_id: str
    status: str
    message: str


class RunSummaryResponse(BaseModel):
    """Compact summary row for the runs list endpoint."""

    run_id: str
    status: str
    prompt: str
    project_name: str = "generated-service"
    started_at: str = ""
    finished_at: str = ""
    duration_seconds: float = 0.0
    iterations: int = 0
    passed: bool = False
    metrics: dict[str, Any] = Field(default_factory=dict)


class GraphContextRequest(BaseModel):
    """Keyword lookup request against Neo4j."""

    keywords: list[str] = Field(..., min_length=1)
    limit: int = Field(default=25, ge=1, le=100)


class RAGSearchRequest(BaseModel):
    """Semantic similarity search request against ChromaDB."""

    query: str = Field(..., min_length=1, max_length=2000)
    collection: Literal["all", "requirements", "code", "docs"] = "all"
    top_k: int = Field(default=5, ge=1, le=20)


class RAGIndexRequest(BaseModel):
    """Request to index a document or code snippet into ChromaDB."""

    collection: Literal["requirements", "code", "docs"] = "docs"
    source: str = Field(..., min_length=1)
    content: str = Field(..., min_length=1)
    doc_type: str = Field(default="document")
    run_id: str | None = None
