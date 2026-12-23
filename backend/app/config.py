"""Centralized environment-based configuration using Pydantic Settings."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LLMProvider = Literal["gemini", "groq", "ollama"]
ChromaMode = Literal["http", "persistent"]
EmbeddingProvider = Literal["default", "ollama"]
LogFormat = Literal["console", "json"]

DEFAULT_LLM_MODELS: dict[str, str] = {
    "gemini": "gemini-3.5-flash-lite",
    "groq": "llama-3.3-70b-versatile",
    "ollama": "llama3.1:8b",
}

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE_PATH = PROJECT_ROOT / ".env"


class Settings(BaseSettings):
    """Typed application settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=(str(ENV_FILE_PATH), ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Application ---
    app_name: str = "Multi-Agent AI Software Engineering Assistant"
    app_version: str = "0.1.0"
    app_env: Literal["development", "staging", "production"] = "development"
    debug: bool = True
    api_prefix: str = "/api/v1"
    backend_host: str = "0.0.0.0"
    backend_port: int = Field(default=8000, ge=1, le=65535)
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000"
    runs_dir: str = "./runs"

    # --- Logging ---
    log_level: str = "INFO"
    log_format: LogFormat = "console"

    # --- LLM Provider ---
    llm_provider: LLMProvider = "gemini"
    llm_model: str = ""
    llm_temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    llm_max_tokens: int = Field(default=4096, ge=128, le=128000)
    llm_max_retries: int = Field(default=3, ge=0, le=10)
    llm_timeout_seconds: int = Field(default=120, ge=5, le=600)

    gemini_api_key: str = ""
    groq_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434"

    # --- Neo4j Knowledge Graph ---
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "change_me_neo4j_password"
    neo4j_database: str = "neo4j"

    # --- ChromaDB Vector Store ---
    chroma_mode: ChromaMode = "http"
    chroma_host: str = "localhost"
    chroma_port: int = Field(default=8001, ge=1, le=65535)
    chroma_persist_dir: str = "./data/chroma"
    chroma_collection_prefix: str = "mas_kg"
    embedding_provider: EmbeddingProvider = "default"
    embedding_model: str = "all-MiniLM-L6-v2"

    # --- CrewAI Workflow ---
    max_qa_retries: int = Field(default=3, ge=1, le=10)
    crew_verbose: bool = True
    crew_memory: bool = False

    # --- Docker Sandbox ---
    sandbox_enabled: bool = True
    sandbox_allow_skip: bool = False
    sandbox_docker_image: str = "python:3.11-slim"
    sandbox_timeout_seconds: int = Field(default=60, ge=5, le=600)
    sandbox_memory_limit: str = "512m"
    sandbox_cpu_limit: float = Field(default=1.0, gt=0.0, le=16.0)
    sandbox_network_disabled: bool = True

    @field_validator("log_level")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        """Validate and uppercase the configured logging level."""
        level = value.strip().upper()
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if level not in allowed:
            raise ValueError(f"LOG_LEVEL must be one of {sorted(allowed)}, got '{value}'.")
        return level

    @property
    def cors_origins_list(self) -> list[str]:
        """Parse comma-separated CORS origins into a clean list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def resolved_llm_model(self) -> str:
        """Return the configured model name or the default model for the active provider."""
        if self.llm_model.strip():
            return self.llm_model.strip()
        return DEFAULT_LLM_MODELS[self.llm_provider]

    @property
    def litellm_model_id(self) -> str:
        """Return the provider-prefixed model identifier expected by CrewAI/LiteLLM."""
        model = self.resolved_llm_model
        if "/" in model:
            return model
        return f"{self.llm_provider}/{model}"

    @property
    def runs_path(self) -> Path:
        """Return the resolved Path for storing run artifacts."""
        return Path(self.runs_dir).expanduser().resolve()

    @property
    def chroma_persist_path(self) -> Path:
        """Return the resolved Path for persistent ChromaDB storage."""
        return Path(self.chroma_persist_dir).expanduser().resolve()

    def ensure_runtime_dirs(self) -> None:
        """Create required runtime directories if they do not exist."""
        self.runs_path.mkdir(parents=True, exist_ok=True)
        if self.chroma_mode == "persistent":
            self.chroma_persist_path.mkdir(parents=True, exist_ok=True)

    def has_llm_credentials(self) -> bool:
        """Check whether the active LLM provider has the credentials it needs."""
        if self.llm_provider == "gemini":
            return bool(self.gemini_api_key.strip())
        if self.llm_provider == "groq":
            return bool(self.groq_api_key.strip())
        if self.llm_provider == "ollama":
            return bool(self.ollama_base_url.strip())
        return False

    def public_summary(self) -> dict[str, Any]:
        """Return a non-secret summary of active configuration for health endpoints."""
        return {
            "app_name": self.app_name,
            "version": self.app_version,
            "environment": self.app_env,
            "llm": {
                "provider": self.llm_provider,
                "model": self.resolved_llm_model,
                "litellm_id": self.litellm_model_id,
                "credentials_configured": self.has_llm_credentials(),
                "temperature": self.llm_temperature,
                "max_retries": self.llm_max_retries,
            },
            "neo4j": {
                "uri": self.neo4j_uri,
                "database": self.neo4j_database,
            },
            "chromadb": {
                "mode": self.chroma_mode,
                "host": self.chroma_host,
                "port": self.chroma_port,
                "embedding_provider": self.embedding_provider,
                "embedding_model": self.embedding_model,
            },
            "workflow": {
                "max_qa_retries": self.max_qa_retries,
                "sandbox_enabled": self.sandbox_enabled,
                "sandbox_allow_skip": self.sandbox_allow_skip,
                "sandbox_image": self.sandbox_docker_image,
            },
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached singleton Settings instance."""
    return Settings()
