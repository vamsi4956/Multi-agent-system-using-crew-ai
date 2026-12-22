"""Structured logging configuration for console and JSON output."""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON objects for structured log ingestion."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        for key in ("run_id", "agent", "task", "phase", "duration_ms"):
            if hasattr(record, key):
                payload[key] = getattr(record, key)

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, ensure_ascii=False)


class ConsoleLogFormatter(logging.Formatter):
    """Human-readable log formatter for local development."""

    def __init__(self) -> None:
        super().__init__(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )


def configure_logging(log_level: str = "INFO", log_format: str = "console") -> None:
    """Configure the root logger with either console or JSON formatting."""
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level.upper())

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        JsonLogFormatter() if log_format.lower() == "json" else ConsoleLogFormatter()
    )

    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    # Reduce noise from verbose third-party clients while keeping warnings/errors visible.
    for noisy_logger in (
        "httpx",
        "httpcore",
        "neo4j.notifications",
        "chromadb.telemetry",
        "chromadb.telemetry.product.posthog",
    ):
        logging.getLogger(noisy_logger).setLevel(logging.CRITICAL)
