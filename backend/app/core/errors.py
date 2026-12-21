"""Unified error handling.

Every error leaves the API with the same shape::

    {"error": {"code": "<snake_case>", "message": "<text>", "details": {...}}}
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import marshmallow as ma
from flask import current_app, jsonify, request
from flask_smorest import Api
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm.exc import StaleDataError
from werkzeug.exceptions import HTTPException, InternalServerError

if TYPE_CHECKING:
    from flask import Flask, Response
    from flask_jwt_extended import JWTManager


# --------------------------------------------------------------------------- #
# Application exceptions (raised from services)
# --------------------------------------------------------------------------- #
class AppError(Exception):
    """Base class for expected, client-facing errors."""

    status_code = 400
    code = "bad_request"
    message = "Solicitud inválida."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        details: dict[str, Any] | None = None,
        status_code: int | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = message or self.message
        self.code = code or self.code
        self.details = details or {}
        self.headers = headers or {}
        if status_code is not None:
            self.status_code = status_code
        super().__init__(self.message)


class ValidationError(AppError):
    status_code = 422
    code = "validation_error"
    message = "Los datos enviados no son válidos."


class UnauthorizedError(AppError):
    status_code = 401
    code = "authorization_required"
    message = "Autenticación requerida."


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"
    message = "No tiene permisos para realizar esta acción."


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"
    message = "El recurso solicitado no existe."


class ConflictError(AppError):
    status_code = 409
    code = "conflict"
    message = "La operación entra en conflicto con el estado actual del recurso."


class TooManyRequestsError(AppError):
    status_code = 429
    code = "too_many_requests"
    message = "Demasiadas solicitudes. Intente nuevamente más tarde."


def field_error(field: str, message: str) -> dict[str, Any]:
    """``details`` for a field error, webargs style. Dotted paths nest (``lines.0.quantity`` ->
    ``{"lines": {"0": {"quantity": [message]}}}``)."""
    parts = field.split(".")
    node: Any = [message]
    for part in reversed(parts):
        node = {part: node}
    return {"errors": {"json": node}}


# --------------------------------------------------------------------------- #
# Database integrity errors -> unified error shape (never a 500)
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ConstraintError:
    status_code: int
    code: str
    message: str
    field: str | None = None


CONFLICT_MESSAGE = "La operación entra en conflicto con el estado actual del recurso."
CONCURRENCY_CONFLICT = "concurrency_conflict"
# Deadlock detected / serialization failure / lock not available: safe for the client to retry.
RETRYABLE_SQLSTATES = frozenset({"40P01", "40001", "55P03"})

# Specific constraints registered by modules (constraint name -> client error).
_CONSTRAINT_ERRORS: dict[str, ConstraintError] = {}

# Fallback by SQLSTATE class.
_SQLSTATE_ERRORS: dict[str, ConstraintError] = {
    "23505": ConstraintError(409, "duplicate_value", "Ya existe un registro con esos datos."),
    "23503": ConstraintError(
        409, "reference_conflict", "La operación viola una referencia entre registros."
    ),
    "23514": ConstraintError(422, "constraint_violation", "Los datos no cumplen las reglas."),
    "23502": ConstraintError(422, "validation_error", "Falta un dato obligatorio."),
    "23P01": ConstraintError(409, "conflict", CONFLICT_MESSAGE),
}


def register_constraint_error(
    constraint_name: str,
    status_code: int,
    code: str,
    message: str,
    *,
    field: str | None = None,
) -> None:
    """Map a database constraint (by name) to a specific client-facing error."""
    _CONSTRAINT_ERRORS[constraint_name] = ConstraintError(status_code, code, message, field)


def integrity_error_to_app_error(error: IntegrityError) -> AppError:
    """Translate a SQLAlchemy ``IntegrityError`` (PostgreSQL/psycopg) to an ``AppError``.

    Only the constraint name and SQLSTATE reach the client; never the SQL or row values.
    """
    orig = getattr(error, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    diag = getattr(orig, "diag", None)
    constraint = getattr(diag, "constraint_name", None)

    mapped = _CONSTRAINT_ERRORS.get(constraint or "")
    if mapped is None:
        mapped = _SQLSTATE_ERRORS.get(
            sqlstate or "", ConstraintError(409, "conflict", CONFLICT_MESSAGE)
        )
    details: dict[str, Any] = {}
    if constraint:
        details["constraint"] = constraint
    if mapped.field:
        details["errors"] = {"json": {mapped.field: [mapped.message]}}
    return AppError(
        mapped.message, code=mapped.code, details=details, status_code=mapped.status_code
    )


# --------------------------------------------------------------------------- #
# Payload helpers
# --------------------------------------------------------------------------- #
# Spanish messages for common HTTP statuses (werkzeug descriptions are English).
HTTP_MESSAGES: dict[int, str] = {
    400: "Solicitud inválida.",
    401: "Autenticación requerida.",
    403: "No tiene permisos para realizar esta acción.",
    404: "El recurso solicitado no existe.",
    405: "Método no permitido para este recurso.",
    409: "La operación entra en conflicto con el estado actual del recurso.",
    413: "El contenido enviado es demasiado grande.",
    415: "Tipo de contenido no soportado.",
    422: "Los datos enviados no son válidos.",
    429: "Demasiadas solicitudes. Intente nuevamente más tarde.",
    500: "Error interno del servidor.",
    503: "Servicio no disponible.",
}


def _snake_case(name: str) -> str:
    name = re.sub(r"[^0-9a-zA-Z]+", "_", name)
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return name.strip("_").lower() or "error"


def error_payload(code: str, message: str, details: dict[str, Any] | None = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details or {}}}


def error_response(
    status: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[Response, int, dict[str, str]]:
    return jsonify(error_payload(code, message, details)), status, headers or {}


def http_exception_response(error: HTTPException):
    """Translate any werkzeug HTTPException (incl. flask-smorest ``abort``) to our shape."""
    status = error.code or 500
    if status >= 500:
        return error_response(
            status, _snake_case(error.name), HTTP_MESSAGES.get(status, error.name)
        )

    code = "validation_error" if status == 422 else _snake_case(error.name)
    if status == 413:  # MAX_CONTENT_LENGTH exceeded (file uploads)
        code = "file_too_large"
    message = HTTP_MESSAGES.get(status, error.name)
    details: dict[str, Any] = {}
    headers: dict[str, str] = {}

    # Extra data passed to webargs/flask-smorest ``abort(...)``.
    data = getattr(error, "data", None) or {}
    if "message" in data:
        message = str(data["message"])
    if "errors" in data:
        details = {"errors": data["errors"]}
    elif "messages" in data:  # webargs validation errors: {"json": {"field": [...]}}
        details = {"errors": data["messages"]}
    if data.get("headers"):
        headers = dict(data["headers"])
    valid_methods = getattr(error, "valid_methods", None)
    if status == 405 and valid_methods:
        details.setdefault("allowed_methods", sorted(valid_methods))

    response = error_response(status, code, message, details, headers)
    # Keep headers werkzeug sets on the exception itself (e.g. Allow for 405).
    for key, value in error.get_headers():
        if key.lower() != "content-type":
            response[2].setdefault(key, value)
    return response


# --------------------------------------------------------------------------- #
# flask-smorest integration
# --------------------------------------------------------------------------- #
class ErrorBodySchema(ma.Schema):
    code = ma.fields.String(required=True, metadata={"description": "Código snake_case"})
    message = ma.fields.String(required=True, metadata={"description": "Mensaje legible"})
    details = ma.fields.Dict(metadata={"description": "Información adicional"})


class ErrorResponseSchema(ma.Schema):
    """Documents the unified error payload in the OpenAPI spec."""

    error = ma.fields.Nested(ErrorBodySchema, required=True)


class TraceApi(Api):
    """flask-smorest Api whose own error responses use the project error shape."""

    ERROR_SCHEMA = ErrorResponseSchema

    def handle_http_exception(self, error: HTTPException):
        return http_exception_response(error)


# --------------------------------------------------------------------------- #
# Registration
# --------------------------------------------------------------------------- #
NUL_MESSAGE = "No puede contener caracteres nulos."


def _contains_nul(value: Any) -> bool:
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, dict):
        return any(_contains_nul(k) or _contains_nul(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_contains_nul(v) for v in value)
    return False


def reject_nul_bytes() -> None:
    """Global guard: PostgreSQL text cannot hold NUL; reject it with 422, not 500.

    Covers query string, path params, form fields and JSON bodies of every endpoint.
    """
    sources: dict[str, Any] = {
        "query": request.args.to_dict(flat=False),
        "path": request.view_args or {},
        "form": request.form.to_dict(flat=False),
    }
    if request.is_json:
        sources["json"] = request.get_json(silent=True)
    for location, data in sources.items():
        if data and _contains_nul(data):
            raise ValidationError(details={"errors": {location: {"_schema": [NUL_MESSAGE]}}})


def register_error_handlers(app: Flask) -> None:
    app.before_request(reject_nul_bytes)

    @app.errorhandler(AppError)
    def handle_app_error(error: AppError):
        return error_response(
            error.status_code, error.code, error.message, error.details, error.headers
        )

    @app.errorhandler(IntegrityError)
    def handle_integrity_error(error: IntegrityError):
        from app.extensions import db

        db.session.rollback()
        app_error = integrity_error_to_app_error(error)
        current_app.logger.info(
            "Integrity error translated",
            extra={"error_code": app_error.code, "constraint": app_error.details.get("constraint")},
        )
        return error_response(
            app_error.status_code, app_error.code, app_error.message, app_error.details
        )

    @app.errorhandler(StaleDataError)
    def handle_stale_data(error: StaleDataError):
        from app.extensions import db

        db.session.rollback()
        current_app.logger.warning("Concurrent modification detected", exc_info=error)
        return error_response(
            409,
            CONCURRENCY_CONFLICT,
            "El registro fue modificado por otra operación. Reintente.",
        )

    @app.errorhandler(OperationalError)
    def handle_operational_error(error: OperationalError):
        from app.extensions import db

        db.session.rollback()
        orig = getattr(error, "orig", None)
        sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
        if sqlstate in RETRYABLE_SQLSTATES:
            current_app.logger.warning(
                "Retryable database conflict", extra={"sqlstate": sqlstate}, exc_info=error
            )
            return error_response(
                409,
                CONCURRENCY_CONFLICT,
                "La operación entró en conflicto con otra simultánea. Reintente.",
            )
        current_app.logger.exception("Database operational error", exc_info=error)
        return http_exception_response(InternalServerError())

    @app.errorhandler(HTTPException)
    def handle_http_exception(error: HTTPException):
        return http_exception_response(error)

    @app.errorhandler(Exception)
    def handle_unexpected_error(error: Exception):
        # Log full details server-side; never leak them to the client.
        current_app.logger.exception("Unhandled exception", exc_info=error)
        return http_exception_response(InternalServerError())


def register_jwt_handlers(jwt: JWTManager) -> None:
    """Make Flask-JWT-Extended errors use the unified error shape."""

    @jwt.unauthorized_loader
    def _unauthorized(_reason: str):
        return error_response(401, "authorization_required", "Autenticación requerida.")

    @jwt.invalid_token_loader
    def _invalid_token(_reason: str):
        return error_response(401, "invalid_token", "El token de acceso no es válido.")

    @jwt.expired_token_loader
    def _expired_token(_header: dict, _payload: dict):
        return error_response(401, "token_expired", "El token de acceso ha expirado.")

    @jwt.revoked_token_loader
    def _revoked_token(_header: dict, _payload: dict):
        return error_response(401, "token_revoked", "El token ha sido revocado.")

    @jwt.needs_fresh_token_loader
    def _needs_fresh_token(_header: dict, _payload: dict):
        return error_response(401, "fresh_token_required", "Se requiere un token reciente.")

    @jwt.token_verification_failed_loader
    def _verification_failed(_header: dict, _payload: dict):
        return error_response(403, "token_verification_failed", "No se pudo verificar el token.")

    @jwt.user_lookup_error_loader
    def _user_lookup_error(_header: dict, _payload: dict):
        return error_response(
            401, "user_not_found", "El usuario del token no existe o está inactivo."
        )
