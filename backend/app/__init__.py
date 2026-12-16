"""TRACE backend application factory."""

from __future__ import annotations

from pathlib import Path

from flask import Flask

__version__ = "0.1.0"

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


def create_app(config_name: str | None = None) -> Flask:
    """Create and configure the Flask application.

    ``config_name`` is one of ``development``, ``testing`` or ``production``;
    when omitted, ``APP_ENV`` is used.
    """
    from app.core.config import get_config
    from app.core.errors import register_error_handlers, register_jwt_handlers
    from app.extensions import api, cors, db, jwt, migrate, mongo

    app = Flask(__name__)
    app.config.from_object(get_config(config_name))

    # Register models so metadata (and Alembic autogenerate) sees every table.
    from app import models  # noqa: F401

    db.init_app(app)
    migrate.init_app(app, db, directory=str(Path(app.root_path).parent / "migrations"))
    jwt.init_app(app)
    mongo.init_app(app)
    cors.init_app(
        app,
        resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}},
        supports_credentials=True,
    )
    api.init_app(app)

    register_error_handlers(app)
    register_jwt_handlers(jwt)
    _register_blueprints(api)

    @app.after_request
    def _set_security_headers(response):
        for header, value in SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        return response

    return app


def _register_blueprints(api) -> None:
    from app.core.health import blp as health_blp

    api.register_blueprint(health_blp, url_prefix="/api/v1/health")
