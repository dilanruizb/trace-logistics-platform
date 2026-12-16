"""Unified error handling.

Every error leaves the API with the same shape::

    {"error": {"code": "<snake_case>", "message": "<text>", "details": {...}}}
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

import marshmallow as ma
from flask import current_app, jsonify
from flask_smorest import Api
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
    ) -> None:
        self.message = message or self.message
        self.code = code or self.code
        self.details = details or {}
        if status_code is not None:
            self.status_code = status_code
        super().__init__(self.message)


class ValidationError(AppError):
    status_code = 422
    code = "validation_error"
    message = "Los datos enviados no son válidos."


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
def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(AppError)
    def handle_app_error(error: AppError):
        return error_response(error.status_code, error.code, error.message, error.details)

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
