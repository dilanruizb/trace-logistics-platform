"""Auth endpoints (/api/v1/auth). HTTP concerns only (cookies); rules live in services."""

from __future__ import annotations

from flask import after_this_request, current_app, request
from flask.views import MethodView
from flask_jwt_extended import set_refresh_cookies, unset_refresh_cookies
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.auth import services
from app.modules.auth.schemas import AuthResponseSchema, LoginSchema, MeSchema

blp = Blueprint("auth", __name__, description="Autenticación y sesión.")


def _client_info() -> services.ClientInfo:
    user_agent = request.headers.get("User-Agent")
    return services.ClientInfo(
        ip_address=(request.remote_addr or None),
        user_agent=user_agent[:255] if user_agent else None,
    )


def _refresh_cookie() -> str | None:
    return request.cookies.get(current_app.config["JWT_REFRESH_COOKIE_NAME"])


def _csrf_header() -> str | None:
    return request.headers.get(current_app.config["JWT_REFRESH_CSRF_HEADER_NAME"])


def _set_cookies_on_response(refresh_token: str) -> None:
    @after_this_request
    def _set(response):
        lifetime = current_app.config["JWT_REFRESH_TOKEN_EXPIRES"]
        set_refresh_cookies(response, refresh_token, max_age=int(lifetime.total_seconds()))
        response.headers["Cache-Control"] = "no-store"
        return response


def _clear_cookies_on_response(*, only_on_401: bool = False) -> None:
    @after_this_request
    def _clear(response):
        if not only_on_401 or response.status_code == 401:
            unset_refresh_cookies(response)
        response.headers["Cache-Control"] = "no-store"
        return response


@blp.route("/login")
class Login(MethodView):
    @blp.arguments(LoginSchema)
    @blp.response(200, AuthResponseSchema)
    @blp.alt_response(401, description="invalid_credentials")
    @blp.alt_response(429, description="too_many_attempts (cabecera Retry-After)")
    def post(self, data):
        """Iniciar sesión (setea las cookies de refresh y CSRF)"""
        result = services.login(data["email"], data["password"], _client_info())
        _set_cookies_on_response(result.refresh_token)
        return result.body


@blp.route("/refresh")
class Refresh(MethodView):
    @blp.response(200, AuthResponseSchema)
    @blp.alt_response(401, description="invalid_refresh_token | refresh_token_reused")
    def post(self):
        """Rotar el refresh token (cookie + cabecera X-CSRF-TOKEN)"""
        _clear_cookies_on_response(only_on_401=True)
        result = services.refresh(_refresh_cookie(), _csrf_header(), _client_info())
        _set_cookies_on_response(result.refresh_token)
        return result.body


@blp.route("/logout")
class Logout(MethodView):
    @blp.response(204)
    def post(self):
        """Cerrar la sesión actual (revoca la sesión y borra las cookies)"""
        result = services.logout(_refresh_cookie(), _csrf_header())
        _clear_cookies_on_response()
        return result


@blp.route("/logout-all")
class LogoutAll(MethodView):
    @require_permission()
    @blp.response(204)
    def post(self):
        """Cerrar todas las sesiones del usuario"""
        services.logout_all(current_auth())
        _clear_cookies_on_response()


@blp.route("/me")
class Me(MethodView):
    @require_permission()
    @blp.response(200, MeSchema)
    def get(self):
        """Usuario autenticado, roles y permisos efectivos"""
        return services.get_me(current_auth())
