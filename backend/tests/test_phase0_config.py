"""Smoke tests verifying Phase 0 configuration, logging, and health endpoint."""

from __future__ import annotations

import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.logging_config import JsonLogFormatter
from app.main import create_app


def test_default_llm_model_resolution() -> None:
    """Each LLM provider resolves to its expected default LiteLLM identifier."""
    gemini_cfg = Settings(llm_provider="gemini", llm_model="", gemini_api_key="gem-test")
    assert gemini_cfg.resolved_llm_model == "gemini-3.5-flash-lite"
    assert gemini_cfg.litellm_model_id == "gemini/gemini-3.5-flash-lite"
    assert gemini_cfg.has_llm_credentials() is True

    groq_cfg = Settings(llm_provider="groq", llm_model="", groq_api_key="")
    assert groq_cfg.resolved_llm_model == "llama-3.3-70b-versatile"
    assert groq_cfg.litellm_model_id == "groq/llama-3.3-70b-versatile"
    assert groq_cfg.has_llm_credentials() is False

    ollama_cfg = Settings(llm_provider="ollama", llm_model="qwen2.5-coder:7b")
    assert ollama_cfg.litellm_model_id == "ollama/qwen2.5-coder:7b"
    assert ollama_cfg.has_llm_credentials() is True


def test_invalid_log_level_rejected() -> None:
    """Unsupported log levels raise a validation error."""
    with pytest.raises(ValueError, match="LOG_LEVEL"):
        Settings(log_level="VERBOSE")


def test_public_summary_omits_secrets() -> None:
    """Health configuration summary must never leak API keys or DB passwords."""
    cfg = Settings(
        gemini_api_key="gem-super-secret",
        groq_api_key="gsk-super-secret",
        neo4j_password="neo4j-super-secret",
    )
    serialized = json.dumps(cfg.public_summary())
    assert "gem-super-secret" not in serialized
    assert "gsk-super-secret" not in serialized
    assert "neo4j-super-secret" not in serialized


def test_json_log_formatter_includes_context() -> None:
    """JSON formatter serializes structured extra fields when present."""
    formatter = JsonLogFormatter()
    record = logging.LogRecord(
        name="mas.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Agent started",
        args=(),
        exc_info=None,
    )
    record.run_id = "run-123"
    record.agent = "requirements"

    parsed = json.loads(formatter.format(record))
    assert parsed["message"] == "Agent started"
    assert parsed["run_id"] == "run-123"
    assert parsed["agent"] == "requirements"


def test_health_and_root_endpoints() -> None:
    """FastAPI root and /health endpoints respond with HTTP 200."""

    class _FakeService:
        def health_check(self) -> dict[str, str]:
            return {"status": "ok"}

    client = TestClient(create_app(kg_service=_FakeService(), rag_service=_FakeService()))

    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert root_resp.json()["health"] == "/health"

    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    payload = health_resp.json()
    assert payload["status"] == "ok"
    assert "config" in payload
    assert "llm" in payload["config"]
