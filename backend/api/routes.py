"""FastAPI REST API routes for runs, agents, knowledge graph, impact analysis, and RAG."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, StreamingResponse

from agents.definitions import list_agent_metadata
from api.run_manager import RunManager
from api.schemas import (
    CreateRunRequest,
    CreateRunResponse,
    GraphContextRequest,
    RAGIndexRequest,
    RAGSearchRequest,
    RunSummaryResponse,
)
from graph.schema import describe_schema
from graph.service import KnowledgeGraphError

api_router = APIRouter()


def _get_run_manager(request: Request) -> RunManager:
    return request.app.state.run_manager


def _get_kg(request: Request) -> Any:
    return request.app.state.kg_service


def _get_rag(request: Request) -> Any:
    return request.app.state.rag_service


# =============================================================================
# Agents Discovery
# =============================================================================


@api_router.get("/agents", tags=["agents"])
async def get_agents() -> list[dict[str, Any]]:
    """List the five specialized CrewAI agents and their Pydantic schema contracts."""
    return list_agent_metadata()


# =============================================================================
# Workflow Runs & Live Progress
# =============================================================================


@api_router.post(
    "/runs",
    response_model=CreateRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["runs"],
)
async def create_run(payload: CreateRunRequest, request: Request) -> CreateRunResponse:
    """Submit a natural-language feature request to start a new multi-agent run."""
    manager = _get_run_manager(request)
    created = manager.start_run(
        prompt=payload.prompt,
        project_name=payload.project_name,
        target_language=payload.target_language,
        target_framework=payload.target_framework,
        max_retries=payload.max_retries,
    )
    return CreateRunResponse(
        run_id=created["run_id"],
        status=created["status"],
        message="Run queued successfully. Poll /runs/{run_id} or subscribe to /runs/{run_id}/stream.",
    )


@api_router.get("/runs", response_model=list[RunSummaryResponse], tags=["runs"])
async def list_runs(request: Request) -> list[RunSummaryResponse]:
    """List all workflow runs (most recent first)."""
    manager = _get_run_manager(request)
    rows = manager.list_runs()
    return [
        RunSummaryResponse(
            run_id=row.get("run_id", ""),
            status=row.get("status", "unknown"),
            prompt=row.get("prompt", ""),
            project_name=row.get("project_name", "generated-service"),
            started_at=row.get("started_at", ""),
            finished_at=row.get("finished_at", ""),
            duration_seconds=float(row.get("duration_seconds", 0.0)),
            iterations=int(row.get("iterations", 0)),
            passed=bool(row.get("passed", False)),
            metrics=dict(row.get("metrics") or {}),
        )
        for row in rows
    ]


@api_router.get("/runs/{run_id}", tags=["runs"])
async def get_run_detail(run_id: str, request: Request) -> dict[str, Any]:
    """Retrieve full status, per-agent progress, test report, and metrics for a run."""
    manager = _get_run_manager(request)
    data = manager.get_run(run_id)
    if data is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")
    return data


@api_router.get("/runs/{run_id}/events", tags=["runs"])
async def get_run_events(run_id: str, request: Request) -> list[dict[str, Any]]:
    """Retrieve the structured event audit log for a run."""
    manager = _get_run_manager(request)
    if manager.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")
    return manager.get_events(run_id)


@api_router.get("/runs/{run_id}/stream", tags=["runs"])
async def stream_run_events(run_id: str, request: Request) -> StreamingResponse:
    """Stream live run events over Server-Sent Events (SSE)."""
    manager = _get_run_manager(request)
    if manager.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")

    async def event_generator() -> AsyncIterator[str]:
        cursor = 0
        idle_ticks = 0
        for _ in range(3600):  # Safety cap (~30 minutes at 0.5s polling)
            if await request.is_disconnected():
                break
            events = manager.get_events(run_id)
            emitted = False
            while cursor < len(events):
                ev = events[cursor]
                yield f"data: {json.dumps(ev, default=str)}\n\n"
                cursor += 1
                emitted = True
            current = manager.get_run(run_id)
            if current and manager.is_terminal(str(current.get("status", ""))):
                if cursor >= len(manager.get_events(run_id)):
                    break
            if emitted:
                idle_ticks = 0
            else:
                idle_ticks += 1
                if idle_ticks >= 20:  # keep-alive comment every ~10s
                    yield ": keepalive\n\n"
                    idle_ticks = 0
            await asyncio.sleep(0.5)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@api_router.get("/runs/{run_id}/artifacts", tags=["runs"])
async def get_run_artifacts(run_id: str, request: Request) -> dict[str, Any]:
    """Return all generated workspace files and contents for a run."""
    manager = _get_run_manager(request)
    if manager.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")
    files = manager.get_artifacts(run_id)
    return {"run_id": run_id, "count": len(files), "files": files}


@api_router.post("/runs/{run_id}/pause", tags=["runs"])
async def pause_run(run_id: str, request: Request) -> dict[str, Any]:
    """Request cooperative pause for a running workflow."""
    manager = _get_run_manager(request)
    try:
        return manager.pause_run(run_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@api_router.post("/runs/{run_id}/stop", tags=["runs"])
async def stop_run(run_id: str, request: Request) -> dict[str, Any]:
    """Request cooperative stop for a running workflow."""
    manager = _get_run_manager(request)
    try:
        return manager.stop_run(run_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@api_router.post(
    "/runs/{run_id}/resume",
    response_model=CreateRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["runs"],
)
async def resume_run(run_id: str, request: Request) -> CreateRunResponse:
    """Resume a stopped, errored, or failed run from its latest saved checkpoint."""
    manager = _get_run_manager(request)
    try:
        resumed = manager.resume_run(run_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return CreateRunResponse(
        run_id=resumed["run_id"],
        status=resumed["status"],
        message="Run resumed from saved checkpoints.",
    )


@api_router.post(
    "/runs/{run_id}/rebuild",
    response_model=CreateRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["runs"],
)
async def rebuild_run(run_id: str, request: Request) -> CreateRunResponse:
    """Start a fresh run using the exact parameters of an existing run."""
    manager = _get_run_manager(request)
    try:
        rebuilt = manager.rebuild_run(run_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return CreateRunResponse(
        run_id=rebuilt["run_id"],
        status=rebuilt["status"],
        message="Rebuild started as a new run.",
    )


@api_router.delete("/runs/{run_id}", tags=["runs"])
async def delete_run(run_id: str, request: Request) -> dict[str, Any]:
    """Delete a completed/failed run and its persisted artifacts."""
    manager = _get_run_manager(request)
    try:
        deleted = manager.delete_run(run_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")
    return {"deleted": True, "run_id": run_id}


@api_router.delete("/runs", tags=["runs"])
async def clear_runs(request: Request) -> dict[str, Any]:
    """Delete all non-active run history entries and their artifacts."""
    manager = _get_run_manager(request)
    return manager.clear_history()


@api_router.get("/runs/{run_id}/download", tags=["runs"])
async def download_run_zip(run_id: str, request: Request) -> FileResponse:
    """Package and download all generated files for a run as a ZIP archive."""
    manager = _get_run_manager(request)
    if manager.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")
    zip_path = manager.create_zip(run_id)
    return FileResponse(
        path=zip_path,
        media_type="application/zip",
        filename=f"{run_id}.zip",
    )


# =============================================================================
# Knowledge Graph & Impact Analysis
# =============================================================================


@api_router.get("/graph/schema", tags=["graph"])
async def get_graph_schema() -> dict[str, Any]:
    """Return the Knowledge Graph node labels, relationship types, and canonical patterns."""
    return describe_schema()


@api_router.get("/graph/stats", tags=["graph"])
async def get_graph_stats(request: Request) -> dict[str, Any]:
    """Return node and relationship counts across Neo4j."""
    try:
        return _get_kg(request).get_stats().model_dump()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Knowledge graph unavailable: {exc}") from exc


@api_router.get("/graph/subgraph", tags=["graph"])
async def get_graph_subgraph(
    request: Request,
    run_id: str | None = Query(default=None),
    limit: int = Query(default=250, ge=1, le=1000),
) -> dict[str, Any]:
    """Fetch a graph slice (optionally filtered by run_id) for dashboard visualization."""
    try:
        return _get_kg(request).get_subgraph(run_id=run_id, limit=limit).model_dump()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Knowledge graph unavailable: {exc}") from exc


@api_router.get("/graph/traceability", tags=["graph"])
async def get_graph_traceability(
    request: Request,
    run_id: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    """Return end-to-end Requirement -> Service -> Endpoint -> Function -> Test traceability."""
    try:
        rows = _get_kg(request).get_traceability_matrix(run_id=run_id)
        return [row.model_dump() for row in rows]
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Knowledge graph unavailable: {exc}") from exc


@api_router.get("/graph/coverage", tags=["graph"])
async def get_graph_coverage(
    request: Request,
    run_id: str | None = Query(default=None),
) -> dict[str, Any]:
    """Compute Requirement-to-passing-TestCase traceability coverage percentage."""
    try:
        return _get_kg(request).get_traceability_coverage(run_id=run_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Knowledge graph unavailable: {exc}") from exc


@api_router.get("/graph/reusable-functions", tags=["graph"])
async def get_reusable_functions(
    request: Request,
    keywords: str = Query(default="", description="Comma-separated filter keywords."),
    limit: int = Query(default=30, ge=1, le=100),
) -> list[dict[str, Any]]:
    """List existing Function nodes for reuse analysis."""
    kw_list = [item.strip() for item in keywords.split(",") if item.strip()]
    try:
        return _get_kg(request).find_reusable_functions(keywords=kw_list, limit=limit)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Knowledge graph unavailable: {exc}") from exc


@api_router.post("/graph/context", tags=["graph"])
async def query_graph_context(payload: GraphContextRequest, request: Request) -> dict[str, Any]:
    """Query Neo4j for nodes and relationships matching the supplied keywords."""
    try:
        return _get_kg(request).get_context_for_keywords(payload.keywords, limit=payload.limit).model_dump()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Knowledge graph unavailable: {exc}") from exc


@api_router.get("/graph/impact/{node_id}", tags=["graph"])
async def run_impact_analysis(
    node_id: str,
    request: Request,
    max_depth: int = Query(default=6, ge=1, le=10),
) -> dict[str, Any]:
    """Analyze downstream services, endpoints, models, functions, and tests impacted by a node."""
    try:
        return _get_kg(request).analyze_impact(node_id, max_depth=max_depth).model_dump()
    except KnowledgeGraphError as exc:
        if "not found" in str(exc).lower():
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Knowledge graph unavailable: {exc}") from exc


# =============================================================================
# RAG Vector Store
# =============================================================================


@api_router.get("/rag/stats", tags=["rag"])
async def get_rag_stats(request: Request) -> dict[str, Any]:
    """Return ChromaDB collection statistics."""
    try:
        return _get_rag(request).get_stats()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"RAG store unavailable: {exc}") from exc


@api_router.post("/rag/search", tags=["rag"])
async def search_rag(payload: RAGSearchRequest, request: Request) -> dict[str, Any]:
    """Run semantic similarity search across ChromaDB collections."""
    col_key = None if payload.collection == "all" else payload.collection
    try:
        chunks = _get_rag(request).retrieve(
            payload.query, collection_key=col_key, n_results=payload.top_k
        )
        return {
            "query": payload.query,
            "count": len(chunks),
            "results": [c.model_dump() for c in chunks],
        }
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"RAG search failed: {exc}") from exc


@api_router.post("/rag/index", tags=["rag"])
async def index_rag_document(payload: RAGIndexRequest, request: Request) -> dict[str, Any]:
    """Index a text or code document directly into ChromaDB."""
    try:
        rag = _get_rag(request)
        if payload.collection == "code":
            count = rag.index_code_file(payload.source, payload.content, run_id=payload.run_id)
        else:
            count = rag.index_text(
                payload.collection,
                payload.content,
                source=payload.source,
                doc_type=payload.doc_type,
                run_id=payload.run_id,
            )
        return {"source": payload.source, "collection": payload.collection, "chunks_indexed": count}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"RAG indexing failed: {exc}") from exc
