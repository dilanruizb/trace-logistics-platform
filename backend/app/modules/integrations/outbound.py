"""Outbound webhook client: SSRF guard, HMAC signature and a pinned, redirect-free HTTP call.

- Only http(s); https mandatory when ``INTEGRATIONS_REQUIRE_HTTPS`` (production); no credentials in
  the URL.
- Every address the host resolves to must be public (not private, loopback, link-local, metadata,
  multicast, reserved...) unless ``INTEGRATIONS_ALLOW_PRIVATE_HOSTS`` (never in production). The
  connection is made to the validated IP (no second DNS lookup: DNS rebinding) while TLS still
  verifies the original host name.
- Redirects are never followed (3xx is a failure). Response bodies are discarded (max 1 KiB read).
- The signing secret is read from the environment variable named by the endpoint; it is never
  stored, logged nor returned.
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import ipaddress
import os
import socket
import ssl
import time
import uuid
from dataclasses import dataclass
from urllib.parse import urlsplit

from flask import current_app

USER_AGENT = "TRACE-Webhook/1.0"
MAX_URL_LENGTH = 500
# Variables that hold platform secrets: never usable as a webhook signing secret.
RESERVED_SECRET_ENV_PREFIXES = (
    "SECRET_KEY",
    "JWT_",
    "DATABASE_",
    "TEST_DATABASE_",
    "POSTGRES_",
    "MONGO_",
    "SMTP_",
    "CARRIER_WEBHOOK",
    "SEED_",
    "FLASK_",
    "APP_",
    "AWS_",
    "PATH",
    "HOME",
)


class UrlRejected(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class SendResult:
    ok: bool
    status_code: int | None
    error: str | None
    duration_ms: int


def secret_env_allowed(name: str) -> bool:
    return not name.startswith(RESERVED_SECRET_ENV_PREFIXES)


def read_secret(name: str | None) -> str | None:
    if not name or not secret_env_allowed(name):
        return None
    value = os.environ.get(name)
    return value if value else None


def sign(secret: str, timestamp: str, body: bytes) -> str:
    digest = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256)
    return f"sha256={digest.hexdigest()}"


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def resolve_public_addresses(host: str, port: int) -> list[str]:
    """Resolve ``host`` and return its addresses; raise ``UrlRejected`` if any is not public."""
    allow_private = bool(current_app.config.get("INTEGRATIONS_ALLOW_PRIVATE_HOSTS"))
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise UrlRejected(
            "integration_host_unresolvable", "No se pudo resolver el host de la URL."
        ) from exc
    addresses = list(dict.fromkeys(str(info[4][0]) for info in infos))
    if not addresses:
        raise UrlRejected("integration_host_unresolvable", "No se pudo resolver el host de la URL.")
    if not allow_private and not all(_is_public(address) for address in addresses):
        raise UrlRejected(
            "integration_host_not_allowed",
            "El host de la URL no está permitido (red privada, local o reservada).",
        )
    return addresses


def validate_url(url: str) -> tuple[str, str, int, list[str]]:
    """Validate ``url``; return ``(scheme, host, port, addresses)`` or raise ``UrlRejected``."""
    if len(url) > MAX_URL_LENGTH or any(ch.isspace() or ord(ch) < 32 for ch in url):
        raise UrlRejected("integration_url_invalid", "La URL no es válida.")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise UrlRejected("integration_url_invalid", "La URL no es válida.") from exc
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not parts.hostname:
        raise UrlRejected("integration_url_invalid", "La URL debe ser http(s) con un host.")
    if current_app.config.get("INTEGRATIONS_REQUIRE_HTTPS") and scheme != "https":
        raise UrlRejected("integration_url_not_https", "En producción la URL debe ser https.")
    if parts.username or parts.password:
        raise UrlRejected("integration_url_invalid", "La URL no puede incluir credenciales.")
    host = parts.hostname.rstrip(".").lower()
    port = port or (443 if scheme == "https" else 80)
    return scheme, host, port, resolve_public_addresses(host, port)


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, ip: str, timeout: int) -> None:
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self) -> None:
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, port: int, ip: str, timeout: int) -> None:
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip
        self._tls = ssl.create_default_context()

    def connect(self) -> None:
        raw = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._tls.wrap_socket(raw, server_hostname=self.host)


def post_signed(
    url: str, body: bytes, *, secret: str, event_id: str, event_type: str
) -> SendResult:
    """POST ``body`` (JSON) signed with ``secret``. Never raises; failures go in the result."""
    started = time.monotonic()

    def result(ok: bool, status: int | None, error: str | None) -> SendResult:
        return SendResult(ok, status, error, int((time.monotonic() - started) * 1000))

    try:
        scheme, host, port, addresses = validate_url(url)
    except UrlRejected as exc:
        return result(False, None, exc.message)
    timeout = int(current_app.config.get("NOTIFY_TIMEOUT_SECONDS") or 10)
    timestamp = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
        "X-Trace-Signature": sign(secret, timestamp, body),
        "X-Trace-Timestamp": timestamp,
        "X-Trace-Event-Id": event_id,
        "X-Trace-Event-Type": event_type,
    }
    parts = urlsplit(url)
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    connection_class = _PinnedHTTPSConnection if scheme == "https" else _PinnedHTTPConnection
    last_error = "No se pudo conectar."
    for address in addresses:
        connection = connection_class(host, port, address, timeout)
        try:
            connection.request("POST", target, body=body, headers=headers)
            response = connection.getresponse()
            response.read(1024)
            status = response.status
            if 200 <= status < 300:
                return result(True, status, None)
            if 300 <= status < 400:
                return result(False, status, f"HTTP {status}: redirección no seguida.")
            return result(False, status, f"HTTP {status}")
        except ssl.SSLError as exc:
            return result(False, None, f"Error TLS: {type(exc).__name__}")
        except TimeoutError:
            last_error = "Tiempo de espera agotado."
        except (OSError, http.client.HTTPException) as exc:
            last_error = f"Error de conexión: {type(exc).__name__}"
        finally:
            connection.close()
    return result(False, None, last_error)


def new_event_id() -> str:
    return str(uuid.uuid4())
