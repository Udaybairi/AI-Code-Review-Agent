"""JSON logging with correlation fields bound from contextvars (Decision H: logs + agent_runs)."""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime

from codeguardian.core.context import agent_var, node_var, request_id_var, review_id_var


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key, var in (
            ("request_id", request_id_var),
            ("review_id", review_id_var),
            ("node", node_var),
            ("agent", agent_var),
        ):
            value = var.get()
            if value:
                payload[key] = value
        extra = getattr(record, "fields", None)
        if isinstance(extra, dict):
            payload.update(extra)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    for noisy in ("httpx", "httpcore", "google_genai", "uvicorn.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def log_fields(**fields: object) -> dict[str, object]:
    """Use as `logger.info("msg", extra=log_fields(a=1))`. Never pass code or prompts here."""
    return {"fields": fields}
