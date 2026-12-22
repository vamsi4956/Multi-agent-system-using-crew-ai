"""Configurable embedding function factory for ChromaDB."""

from __future__ import annotations

from typing import Any

from chromadb.utils import embedding_functions

from app.config import Settings, get_settings


def build_embedding_function(settings: Settings | None = None) -> Any:
    """Create the ChromaDB embedding function matching environment configuration.

    Supported providers:
    - ``default``: local ONNX ``all-MiniLM-L6-v2`` bundled with ChromaDB (no API key needed)
    - ``ollama``: local Ollama embeddings endpoint
    """
    cfg = settings or get_settings()
    provider = cfg.embedding_provider.lower()

    if provider == "default":
        return embedding_functions.DefaultEmbeddingFunction()

    if provider == "ollama":
        url = f"{cfg.ollama_base_url.rstrip('/')}/api/embeddings"
        model_name = (
            cfg.embedding_model
            if cfg.embedding_model and cfg.embedding_model != "all-MiniLM-L6-v2"
            else "nomic-embed-text"
        )
        return embedding_functions.OllamaEmbeddingFunction(
            url=url,
            model_name=model_name,
        )

    raise ValueError(
        f"Unsupported EMBEDDING_PROVIDER '{cfg.embedding_provider}'. "
        "Choose one of: default, ollama."
    )
