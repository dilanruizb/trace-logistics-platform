"""Helpers for the Etapa 11 tests: outbox / dispatcher access, a fake SMTP server and a fake
webhook receiver (both real sockets served from a thread of the test process)."""

from __future__ import annotations

import http.server
import json
import socket
import socketserver
import threading
import time
import warnings
from collections.abc import Iterable
from contextlib import contextmanager
from typing import Any

import sqlalchemy as sa

from app.extensions import db
from tests.helpers import API

__all__ = [
    "API",
    "FakeSmtpServer",
    "WebhookReceiver",
    "closed_port",
    "db_exec",
    "db_rows",
    "db_scalar",
    "dispatch",
    "inbox",
    "make_due",
    "notifications_of",
    "outbox",
    "tolerate_array_any_deprecation",
]


# --------------------------------------------------------------------------- database access
def db_rows(app, statement: str, **params: Any) -> list[dict[str, Any]]:
    with app.app_context():
        try:
            result = db.session.execute(sa.text(statement), params)
            return [dict(row._mapping) for row in result]
        finally:
            db.session.remove()


def db_scalar(app, statement: str, **params: Any) -> Any:
    with app.app_context():
        try:
            return db.session.scalar(sa.text(statement), params)
        finally:
            db.session.remove()


def db_exec(app, statement: str, **params: Any) -> None:
    with app.app_context():
        try:
            db.session.execute(sa.text(statement), params)
            db.session.commit()
        finally:
            db.session.remove()


def outbox(app, event_type: str | None = None, **where: Any) -> list[dict[str, Any]]:
    clauses = ["true"]
    params: dict[str, Any] = {}
    if event_type:
        clauses.append("event_type = :event_type")
        params["event_type"] = event_type
    for key, value in where.items():
        clauses.append(f"{key} = :{key}")
        params[key] = value
    return db_rows(
        app,
        f"SELECT * FROM notification_outbox WHERE {' AND '.join(clauses)} ORDER BY created_at, id",  # noqa: S608
        **params,
    )


@contextmanager
def tolerate_array_any_deprecation():
    """``IntegrationEndpoint.event_types.any()`` (integrations/services.py ``enqueue_webhooks``)
    uses ``ARRAY.Comparator.any``, deprecated in SQLAlchemy 2.1: the project's pytest filter turns
    it into an error inside ``app.*``. Defect D-1 is reproduced by
    ``test_integrations_defects.py``; every other test ignores that one warning so it can still
    exercise the fan-out. Remove this once the application is fixed."""
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message=r".*ARRAY\.Comparator\.any.*")
        yield


def dispatch(app, rounds: int = 1) -> dict[str, Any]:
    """Run ``rounds`` dispatcher rounds in their own app context; returns the last result."""
    from app.modules.notifications.dispatcher import process_batch

    result: dict[str, Any] = {}
    for _ in range(rounds):
        with app.app_context(), tolerate_array_any_deprecation():
            try:
                result = process_batch()
            finally:
                db.session.remove()
    return result


def make_due(app, table: str = "notification_deliveries") -> None:
    """Make every PENDING delivery due now (skips the real backoff / lease waits)."""
    due = "next_attempt_at = now() - interval '1 second'"
    db_exec(app, f"UPDATE {table} SET {due} WHERE status = 'PENDING'")  # noqa: S608


def inbox(client, headers, **query: Any) -> dict[str, Any]:
    response = client.get(f"{API}/notifications", headers=headers, query_string=query or None)
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def notifications_of(app, email: str) -> list[dict[str, Any]]:
    return db_rows(
        app,
        "SELECT n.* FROM notifications n JOIN users u ON u.id = n.user_id "
        "WHERE u.email = :e ORDER BY n.created_at, n.id",
        e=email,
    )


# --------------------------------------------------------------------------- sockets
def closed_port() -> int:
    """A TCP port on which nothing listens (connection refused)."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _ThreadedServer(socketserver.ThreadingMixIn):
    daemon_threads = True
    allow_reuse_address = True


# --------------------------------------------------------------------------- fake SMTP
class _SmtpHandler(socketserver.StreamRequestHandler):
    def _send(self, line: str) -> None:
        self.wfile.write(line.encode() + b"\r\n")
        self.wfile.flush()

    def handle(self) -> None:
        server: FakeSmtpServer = self.server.owner  # type: ignore[attr-defined]
        self._send("220 trace-test ESMTP")
        sender, recipients = "", []
        while True:
            raw = self.rfile.readline()
            if not raw:
                return
            line = raw.decode(errors="replace").strip()
            upper = line.upper()
            if upper.startswith(("EHLO", "HELO")):
                self._send("250 trace-test")
            elif upper.startswith("MAIL FROM"):
                sender, recipients = line[10:].strip(), []
                self._send("250 OK")
            elif upper.startswith("RCPT TO"):
                recipients.append(line[8:].strip())
                self._send("250 OK")
            elif upper == "DATA":
                if server.reject_data:
                    self._send("451 4.3.0 temporary failure")
                    continue
                self._send("354 End data with <CR><LF>.<CR><LF>")
                chunks = []
                while True:
                    part = self.rfile.readline()
                    if part in (b".\r\n", b""):
                        break
                    chunks.append(part)
                server.messages.append(
                    {"from": sender, "to": recipients, "data": b"".join(chunks).decode()}
                )
                self._send("250 OK queued")
            elif upper == "RSET":
                self._send("250 OK")
            elif upper == "QUIT":
                self._send("221 bye")
                return
            else:
                self._send("250 OK")


class _SmtpTcp(_ThreadedServer, socketserver.TCPServer):
    pass


class FakeSmtpServer:
    """Minimal SMTP server (``smtpd`` no longer exists in Python 3.12). ``reject_data`` answers
    ``451`` to DATA (a transient failure the sender must report as an error)."""

    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []
        self.reject_data = False
        self._server = _SmtpTcp(("127.0.0.1", 0), _SmtpHandler)
        self._server.owner = self  # type: ignore[attr-defined]
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> FakeSmtpServer:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()


# --------------------------------------------------------------------------- fake receiver
class WebhookReceiver:
    """HTTP server that records every POST. ``responses``: status codes served in order (the last
    one repeats); ``delay``: seconds to wait before answering (provokes client timeouts);
    ``location``: value of a ``Location`` header sent with 3xx answers."""

    def __init__(
        self,
        responses: Iterable[int] = (200,),
        *,
        delay: float = 0.0,
        location: str | None = None,
    ) -> None:
        self.requests: list[dict[str, Any]] = []
        self.responses = list(responses)
        self.delay = delay
        self.location = location
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length)
                index = len(owner.requests)
                owner.requests.append(
                    {
                        "path": self.path,
                        "headers": dict(self.headers.items()),
                        "body": body,
                        "at": time.time(),
                    }
                )
                if owner.delay:
                    time.sleep(owner.delay)
                status = owner.responses[min(index, len(owner.responses) - 1)]
                try:
                    self.send_response(status)
                    if owner.location and 300 <= status < 400:
                        self.send_header("Location", owner.location)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, *args: Any) -> None:  # silence
                return

        class Server(_ThreadedServer, http.server.HTTPServer):
            pass

        self._server = Server(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/hook"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> WebhookReceiver:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    def json_bodies(self) -> list[Any]:
        return [json.loads(r["body"]) for r in self.requests]
