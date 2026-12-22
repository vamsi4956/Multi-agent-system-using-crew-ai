"""Configurable CrewAI LLM builder supporting Gemini, Groq, and Ollama."""

from __future__ import annotations

from typing import Any

from app.config import Settings, get_settings


def build_llm_kwargs(settings: Settings | None = None) -> dict[str, Any]:
    """Build provider-specific keyword arguments for ``crewai.LLM``.

    Separating kwargs construction from instantiation keeps unit tests fast
    and network-free while guaranteeing no empty secrets are forwarded.
    """
    cfg = settings or get_settings()
    kwargs: dict[str, Any] = {
        "model": cfg.litellm_model_id,
        "temperature": cfg.llm_temperature,
        "max_tokens": cfg.llm_max_tokens,
        "timeout": cfg.llm_timeout_seconds,
        "num_retries": cfg.llm_max_retries,
    }

    if cfg.llm_provider == "gemini":
        if cfg.gemini_api_key.strip():
            kwargs["api_key"] = cfg.gemini_api_key.strip()
    elif cfg.llm_provider == "groq":
        if cfg.groq_api_key.strip():
            kwargs["api_key"] = cfg.groq_api_key.strip()
    elif cfg.llm_provider == "ollama":
        kwargs["base_url"] = cfg.ollama_base_url.strip()

    return kwargs


def ensure_ends_with_user_turn(messages: Any) -> Any:
    """Append a user turn if a chat payload ends on an assistant/model message.

    Gemini rejects requests whose final turn has role ``assistant``/``model``
    with HTTP 400 ("Requests ending with a model turn are not supported.").
    """
    if not isinstance(messages, list) or not messages:
        return messages
    last = messages[-1]
    if isinstance(last, dict) and str(last.get("role", "")).lower() in {"assistant", "model"}:
        if not last.get("tool_calls"):
            return [
                *messages,
                {
                    "role": "user",
                    "content": "Continue and provide the final requested response.",
                },
            ]
    return messages


def build_llm(settings: Settings | None = None) -> Any:
    """Instantiate and return a configured CrewAI ``LLM`` client."""
    from crewai import LLM

    cfg = settings or get_settings()
    kwargs = build_llm_kwargs(cfg)

    if cfg.llm_provider == "gemini":
        try:
            import litellm

            litellm.modify_params = True
        except ImportError:
            pass

        class _GeminiSafeLLM(LLM):
            def call(self, messages: Any = None, *args: Any, **call_kwargs: Any) -> Any:
                return super().call(ensure_ends_with_user_turn(messages), *args, **call_kwargs)

        return _GeminiSafeLLM(**kwargs)

    return LLM(**kwargs)
