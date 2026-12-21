"""Audit context: who/what/where of the current transaction, handed to the PostgreSQL triggers.

``audit_log`` is filled by row triggers (``trg_audit_<table>``) that read the transaction-local
settings ``trace.actor_id``, ``trace.actor_type``, ``trace.source``, ``trace.request_id`` and
``trace.ip`` (``current_setting(..., true)``). The application only has to publish them:

- the values live in ``flask.g`` (one app context = one request or one CLI invocation);
- they are applied with ``set_config(name, value, true)`` (transaction local) as soon as they are
  known, and **re-applied on every new transaction** of the session (``after_begin``): a request
  that commits and keeps working starts a new transaction that must be attributed as well;
- ``set_config(..., false)`` (session level) is never used for requests, so nothing leaks between
  pooled connections. Only ``flask db`` (Alembic opens its own connections) uses a connection-level
  default, see :func:`enable_migration_mode`.

Without any context (tests calling services directly, scripts) nothing is set and the trigger
resolves the actor from ``created_by_id``/``updated_by_id`` or falls back to ``SYSTEM``/``UNKNOWN``.
"""

from __future__ import annotations

import uuid
from typing import Any

import sqlalchemy as sa
from flask import Flask, g, has_app_context, request
from sqlalchemy import event
from sqlalchemy.orm import Session

SETTING_NAMES = {
    "actor_id": "trace.actor_id",
    "actor_type": "trace.actor_type",
    "source": "trace.source",
    "request_id": "trace.request_id",
    "ip": "trace.ip",
}
ACTOR_TYPES = ("USER", "CARRIER_API", "SYSTEM")
SOURCES = ("API", "CLI", "WEBHOOK", "MIGRATION")

_G_KEY = "audit_context"
_REQUEST_ID_MAX = 64
_IP_MAX = 45
_listener_installed = False
_migration_mode = False


def _clean(key: str, value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if key == "request_id":
        return text[:_REQUEST_ID_MAX]
    if key == "ip":
        return text[:_IP_MAX]
    if key == "actor_type" and text not in ACTOR_TYPES:
        raise ValueError(f"actor_type inválido: {text}")
    if key == "source" and text not in SOURCES:
        raise ValueError(f"source inválido: {text}")
    return text


def current_audit_context() -> dict[str, str]:
    """Copy of the context of the running request/command (empty when there is none)."""
    if not has_app_context():
        return {}
    return dict(g.get(_G_KEY, {}))


def _statement(values: dict[str, str]) -> tuple[sa.TextClause, dict[str, str]]:
    """One ``SELECT set_config(...), ...`` with bound parameters (never string concatenation)."""
    parts: list[str] = []
    params: dict[str, str] = {}
    for index, (key, value) in enumerate(sorted(values.items())):
        parts.append(f"set_config(:n{index}, :v{index}, true)")
        params[f"n{index}"] = SETTING_NAMES[key]
        params[f"v{index}"] = value
    return sa.text("SELECT " + ", ".join(parts)), params


def apply_to_connection(connection: Any, values: dict[str, str]) -> None:
    if not values:
        return
    statement, params = _statement(values)
    connection.execute(statement, params)


def set_audit_context(
    *,
    actor_id: uuid.UUID | str | None = None,
    actor_type: str | None = None,
    source: str | None = None,
    request_id: str | None = None,
    ip: str | None = None,
    apply: bool = True,
) -> None:
    """Merge values into the context and (by default) apply them to the open transaction.

    Applying right away matters because the transaction may already be running (authentication
    queries) when the actor becomes known. Later transactions get the values from ``after_begin``.
    """
    if not has_app_context():
        return
    context: dict[str, str] = g.setdefault(_G_KEY, {})
    changed: dict[str, str] = {}
    for key, raw in (
        ("actor_id", actor_id),
        ("actor_type", actor_type),
        ("source", source),
        ("request_id", request_id),
        ("ip", ip),
    ):
        value = _clean(key, raw)
        if value is not None and context.get(key) != value:
            context[key] = value
            changed[key] = value
    if apply and changed:
        from app.extensions import db

        apply_to_connection(db.session.connection(), changed)


def set_actor(user_id: uuid.UUID | str) -> None:
    """Authenticated person behind the transaction (``USER``)."""
    set_audit_context(actor_id=user_id, actor_type="USER")


def set_carrier_webhook_context() -> None:
    """Signed carrier push: no user, the actor is the carrier integration."""
    set_audit_context(actor_type="CARRIER_API", source="WEBHOOK")


def set_cli_context() -> None:
    """``flask`` commands (including seeds): the actor is the system."""
    set_audit_context(actor_type="SYSTEM", source="CLI")


def _after_begin(session: Session, transaction: Any, connection: Any) -> None:
    values = current_audit_context()
    if values:
        apply_to_connection(connection, values)


def _before_request() -> None:
    if not request.path.startswith("/api/"):
        return
    set_audit_context(
        source="API",
        request_id=getattr(g, "request_id", None),
        ip=request.remote_addr,
        apply=False,  # the first transaction of the request picks it up in ``after_begin``
    )


def init_app(app: Flask) -> None:
    """Install the request hook and the (process wide, idempotent) session listener."""
    global _listener_installed
    app.before_request(_before_request)
    if not _listener_installed:
        event.listen(Session, "after_begin", _after_begin)
        _listener_installed = True


# --------------------------------------------------------------------------------------------- #
# Migrations (Alembic uses its own connections, not the Session)
# --------------------------------------------------------------------------------------------- #


def enable_migration_mode(engine: Any) -> None:
    """Mark every connection the engine hands out in this process as ``source=MIGRATION`` /
    ``actor_type=SYSTEM`` (connection-level default; transaction-local values still win).
    Used by ``flask db ...`` only."""
    global _migration_mode
    _migration_mode = True
    if getattr(engine, "_trace_migration_hook", False):
        return
    engine._trace_migration_hook = True

    @event.listens_for(engine, "checkout")
    def _mark(dbapi_connection: Any, _record: Any, _proxy: Any) -> None:
        if not _migration_mode:
            return
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute(
                "SELECT set_config('trace.source', 'MIGRATION', false), "
                "set_config('trace.actor_type', 'SYSTEM', false)"
            )
        finally:
            cursor.close()
        dbapi_connection.commit()
