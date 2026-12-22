"""CrewAI tools connecting agents to the Neo4j Knowledge Graph and ChromaDB RAG layer."""

from __future__ import annotations

import json
import logging
from typing import Any

from crewai.tools import BaseTool
from pydantic import BaseModel, ConfigDict, Field

from graph.schema import describe_schema
from graph.service import KnowledgeGraphService
from rag.service import CollectionKey, RAGService

logger = logging.getLogger(__name__)


class _KeywordsInput(BaseModel):
    keywords: list[str] = Field(
        ...,
        description="List of domain/code keywords to search (e.g., ['checkout', 'payment', 'upi']).",
    )
    limit: int = Field(default=20, ge=1, le=50)


class _OptionalKeywordsInput(BaseModel):
    keywords: list[str] = Field(
        default_factory=list,
        description="Optional keywords to filter existing functions (leave empty to list all).",
    )
    limit: int = Field(default=30, ge=1, le=100)


class _EmptyInput(BaseModel):
    pass


class _ImpactInput(BaseModel):
    node_id: str = Field(..., description="Requirement or artifact node ID (e.g., 'REQ-CHECKOUT-001').")
    max_depth: int = Field(default=6, ge=1, le=10)


class _RAGSearchInput(BaseModel):
    query: str = Field(..., description="Natural-language query for semantic retrieval.")
    collection: str = Field(
        default="all",
        description="Target collection: 'requirements', 'code', 'docs', or 'all'.",
    )
    top_k: int = Field(default=5, ge=1, le=15)


class GraphContextLookupTool(BaseTool):
    """Lookup relevant nodes and relationships in Neo4j by keyword."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    name: str = "graph_context_lookup"
    description: str = (
        "Search the Neo4j knowledge graph by keywords to retrieve existing requirements, "
        "services, endpoints, models, functions, tests, and their relationships."
    )
    args_schema: type[BaseModel] = _KeywordsInput
    kg: Any = Field(default=None, exclude=True)

    def _run(self, keywords: list[str], limit: int = 20) -> str:
        service = self.kg or KnowledgeGraphService()
        try:
            subgraph = service.get_context_for_keywords(keywords, limit=limit)
            return json.dumps(subgraph.model_dump(), ensure_ascii=False, indent=2)
        except Exception as exc:
            logger.warning("graph_context_lookup failed: %s", exc)
            return json.dumps({"error": str(exc), "nodes": [], "edges": []})
        finally:
            if self.kg is None:
                service.close()


class GraphReusableFunctionsTool(BaseTool):
    """Discover existing functions so the Developer agent reuses utilities."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    name: str = "graph_reusable_functions"
    description: str = (
        "Query existing Function nodes (signatures, descriptions, file paths) in Neo4j. "
        "MUST be called before writing new code to avoid duplicating utilities."
    )
    args_schema: type[BaseModel] = _OptionalKeywordsInput
    kg: Any = Field(default=None, exclude=True)

    def _run(self, keywords: list[str] | None = None, limit: int = 30) -> str:
        service = self.kg or KnowledgeGraphService()
        try:
            functions = service.find_reusable_functions(keywords=keywords, limit=limit)
            return json.dumps(functions, ensure_ascii=False, indent=2)
        except Exception as exc:
            logger.warning("graph_reusable_functions failed: %s", exc)
            return json.dumps({"error": str(exc), "functions": []})
        finally:
            if self.kg is None:
                service.close()


class GraphArchitectureSnapshotTool(BaseTool):
    """Fetch existing services, endpoints, database models, and service dependencies."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    name: str = "graph_architecture_snapshot"
    description: str = (
        "Retrieve existing Services, exposed APIEndpoints, DatabaseModels, and dependencies "
        "from the Neo4j knowledge graph to keep new architecture consistent."
    )
    args_schema: type[BaseModel] = _EmptyInput
    kg: Any = Field(default=None, exclude=True)

    def _run(self) -> str:
        service = self.kg or KnowledgeGraphService()
        try:
            snapshot = service.get_architecture_snapshot(limit=100)
            return json.dumps(snapshot, ensure_ascii=False, indent=2)
        except Exception as exc:
            logger.warning("graph_architecture_snapshot failed: %s", exc)
            return json.dumps({"error": str(exc), "services": []})
        finally:
            if self.kg is None:
                service.close()


class GraphSchemaTool(BaseTool):
    """Inspect valid Neo4j node labels, relationship types, and canonical patterns."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    name: str = "graph_schema_inspector"
    description: str = (
        "Return the allowed Neo4j node labels, relationship types, and canonical relationship "
        "patterns so generated Cypher and graph specs strictly match the schema."
    )
    args_schema: type[BaseModel] = _EmptyInput

    def _run(self) -> str:
        return json.dumps(describe_schema(), ensure_ascii=False, indent=2)


class GraphImpactAnalysisTool(BaseTool):
    """Run impact analysis on a Requirement or artifact ID in Neo4j."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    name: str = "graph_impact_analysis"
    description: str = (
        "Given a Requirement or artifact ID, traverse Neo4j to identify all impacted "
        "services, endpoints, database models, functions, files, tests, and documents."
    )
    args_schema: type[BaseModel] = _ImpactInput
    kg: Any = Field(default=None, exclude=True)

    def _run(self, node_id: str, max_depth: int = 6) -> str:
        service = self.kg or KnowledgeGraphService()
        try:
            result = service.analyze_impact(node_id, max_depth=max_depth)
            return json.dumps(result.model_dump(), ensure_ascii=False, indent=2)
        except Exception as exc:
            logger.warning("graph_impact_analysis failed: %s", exc)
            return json.dumps({"error": str(exc), "root_id": node_id, "total_impacted": 0})
        finally:
            if self.kg is None:
                service.close()


class RAGSearchTool(BaseTool):
    """Semantic search over ChromaDB requirements, code, and docs collections."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    name: str = "rag_semantic_search"
    description: str = (
        "Search the ChromaDB vector store for relevant requirement documents, existing code "
        "snippets, API contracts, and technical documentation."
    )
    args_schema: type[BaseModel] = _RAGSearchInput
    rag: Any = Field(default=None, exclude=True)

    def _run(self, query: str, collection: str = "all", top_k: int = 5) -> str:
        service = self.rag or RAGService()
        col_key: CollectionKey | None = None
        normalized = collection.strip().lower()
        if normalized in {"requirements", "code", "docs"}:
            col_key = normalized  # type: ignore[assignment]
        try:
            chunks = service.retrieve(query, collection_key=col_key, n_results=top_k)
            return service.format_context(chunks)
        except Exception as exc:
            logger.warning("rag_semantic_search failed: %s", exc)
            return f"RAG search unavailable: {exc}"


def build_agent_tools(
    kg: KnowledgeGraphService | None = None,
    rag: RAGService | None = None,
) -> dict[str, list[BaseTool]]:
    """Build role-scoped CrewAI tool lists for each of the five agents."""
    context_tool = GraphContextLookupTool(kg=kg)
    reusable_tool = GraphReusableFunctionsTool(kg=kg)
    arch_tool = GraphArchitectureSnapshotTool(kg=kg)
    schema_tool = GraphSchemaTool()
    impact_tool = GraphImpactAnalysisTool(kg=kg)
    rag_tool = RAGSearchTool(rag=rag)

    return {
        "requirements": [context_tool, impact_tool, rag_tool],
        "architect": [schema_tool, arch_tool, context_tool, rag_tool],
        "developer": [reusable_tool, context_tool, schema_tool, rag_tool],
        "qa": [context_tool, impact_tool, rag_tool],
        "devops_docs": [context_tool, arch_tool, rag_tool],
    }
