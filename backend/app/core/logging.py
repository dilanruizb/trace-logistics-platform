"""Structured JSON logging with a per-request id.

Every log record is emitted as a single JSON line with: ``ts``, ``level``, ``logger``, ``message``
and, inside a request, ``request_id``, ``method``, ``path`` (no query string) and ``user_id``.
The access log line adds ``status`` and ``duration_ms``.

Never log passwords, tokens, cookies or request bodies.
"""

from __future__ import annotations

import json
import logging
import re
import sys
import time
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from flask import g, has_request_context, request

if TYPE_CHECKING:
    from flask import Flask, Response

REQUEST_ID_HEADER = "X-Request-ID"
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_HANDLER_FLAG = "_trace_json_handler"

# Standard LogRecord attributes: anything else passed via ``extra=`` is added to the JSON line.
_RESERVED_ATTRS = frozenset(
    vars(logging.LogRecord("x", logging.INFO, "x", 0, "x", None, None)).keys()
) | {"message", "asctime", "taskName"}
# Extra keys that must never reach the logs even if passed by mistake.
_SENSITIVE_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "token",
        "access_token",
        "refresh_token",
        "authorization",
        "cookie",
        "csrf",
        "secret",
    }
)


def get_request_id() -> str | None:
    if has_request_context():
        return getattr(g, "request_id", None)
    return None


def _current_user_id() -> str | None:
    if not has_request_context():
        return None
    auth = getattr(g, "auth", None)
    return str(auth.user_id) if auth is not None else None


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if has_request_context():
            entry["request_id"] = get_request_id()
            entry["method"] = request.method
            entry["path"] = request.path
            entry["user_id"] = _current_user_id()
        for key, value in record.__dict__.items():
            if key in _RESERVED_ATTRS or key.startswith("_"):
                continue
            if key.lower() in _SENSITIVE_KEYS:
                value = "[redacted]"
            entry[key] = value
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str, ensure_ascii=False)


def configure_logging(app: Flask) -> None:
    """Install the JSON handler on the root logger (idempotent) and the request hooks."""
    level = getattr(logging, app.config.get("LOG_LEVEL", "INFO"), logging.INFO)
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, _HANDLER_FLAG, False):
            root.removeHandler(handler)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    setattr(handler, _HANDLER_FLAG, True)
    root.addHandler(handler)
    root.setLevel(level)
    # Flask's default handler would print a second, non-JSON line.
    from flask.logging import default_handler

    app.logger.removeHandler(default_handler)
    app.logger.setLevel(level)

    access_logger = logging.getLogger("trace.access")

    @app.before_request
    def _assign_request_id() -> None:
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        g.request_id = incoming if _REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex
        g.request_started = time.perf_counter()

    @app.after_request
    def _log_request(response: Response) -> Response:
        request_id = getattr(g, "request_id", None)
        if request_id:
            response.headers[REQUEST_ID_HEADER] = request_id
        started = getattr(g, "request_started", None)
        duration_ms = round((time.perf_counter() - started) * 1000, 2) if started else None
        access_logger.info(
            "request",
            extra={"status": response.status_code, "duration_ms": duration_ms},
        )
        return response
