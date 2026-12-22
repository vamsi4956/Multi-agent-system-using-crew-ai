"""FastAPI application entrypoint wiring REST API, Knowledge Graph, RAG, and RunManager."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routes import api_router
from api.run_manager import RunManager
from app.config import Settings, get_settings
from app.logging_config import configure_logging
from graph.service import KnowledgeGraphService
from rag.service import RAGService

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Initialize logging, runtime directories, and shared service handles."""
    settings: Settings = application.state.settings
    configure_logging(log_level=settings.log_level, log_format=settings.log_format)
    settings.ensure_runtime_dirs()

    logger.info(
        "Starting %s v%s (env=%s, llm=%s)",
        settings.app_name,
        settings.app_version,
        settings.app_env,
        settings.litellm_model_id,
    )
    if not settings.has_llm_credentials():
        logger.warning(
            "No credentials detected for LLM provider '%s'. Configure .env before running agents.",
            settings.llm_provider,
        )

    run_mgr = getattr(application.state, "run_manager", None)
    if run_mgr is not None and hasattr(run_mgr, "mark_orphaned_runs_failed"):
        orphaned = run_mgr.mark_orphaned_runs_failed()
        if orphaned:
            logger.warning("Marked %d orphaned run(s) as error after restart.", orphaned)

    yield

    kg = getattr(application.state, "kg_service", None)
    if kg is not None and hasattr(kg, "close"):
        try:
            kg.close()
        except Exception:
            pass
    logger.info("Shutting down %s", settings.app_name)


def create_app(
    *,
    settings: Settings | None = None,
    run_manager: RunManager | None = None,
    kg_service: Any | None = None,
    rag_service: Any | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application with injectable services."""
    cfg = settings or get_settings()

    application = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        description=(
            "Multi-agent AI software engineering assistant powered by CrewAI, "
            "Neo4j Knowledge Graph, and ChromaDB RAG."
        ),
        lifespan=lifespan,
    )

    application.state.settings = cfg
    application.state.kg_service = kg_service if kg_service is not None else KnowledgeGraphService(settings=cfg)
    application.state.rag_service = rag_service if rag_service is not None else RAGService(settings=cfg)
    application.state.run_manager = run_manager if run_manager is not None else RunManager(settings=cfg)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(api_router, prefix=cfg.api_prefix)

    @application.get("/", tags=["system"])
    async def root() -> dict[str, str]:
        """Return basic service metadata and links."""
        return {
            "service": cfg.app_name,
            "version": cfg.app_version,
            "api_prefix": cfg.api_prefix,
            "health": "/health",
            "docs": "/docs",
        }

    @application.get("/health", tags=["system"])
    async def health() -> dict[str, Any]:
        """Return backend health, backing service status, and safe config summary."""
        neo4j_status = application.state.kg_service.health_check()
        chroma_status = application.state.rag_service.health_check()
        all_ok = neo4j_status.get("status") == "ok" and chroma_status.get("status") == "ok"
        return {
            "status": "ok" if all_ok else "degraded",
            "services": {
                "neo4j": neo4j_status,
                "chromadb": chroma_status,
            },
            "config": cfg.public_summary(),
        }

    return application


app = create_app()
