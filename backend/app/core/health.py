"""Health check endpoint: reports API status and connectivity to PostgreSQL and MongoDB."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import marshmallow as ma
import sqlalchemy as sa
from flask import current_app
from flask.views import MethodView
from flask_smorest import Blueprint
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app import __version__
from app.extensions import db, mongo

blp = Blueprint(
    "health",
    __name__,
    description="Estado de la API y de sus dependencias.",
)

SERVICE_UP = "up"
SERVICE_DOWN = "down"


class ServicesSchema(ma.Schema):
    postgres = ma.fields.String(required=True, metadata={"enum": [SERVICE_UP, SERVICE_DOWN]})
    mongodb = ma.fields.String(required=True, metadata={"enum": [SERVICE_UP, SERVICE_DOWN]})


class HealthSchema(ma.Schema):
    status = ma.fields.String(required=True, metadata={"enum": ["ok", "degraded"]})
    version = ma.fields.String(required=True)
    services = ma.fields.Nested(ServicesSchema, required=True)


def check_postgres() -> bool:
    try:
        db.session.execute(text("SELECT 1"))
        return True
    except Exception:
        current_app.logger.warning("Health check: PostgreSQL unreachable", exc_info=True)
        db.session.rollback()
        return False


def check_mongodb() -> bool:
    try:
        mongo.ping()
        return True
    except Exception:
        current_app.logger.warning("Health check: MongoDB unreachable", exc_info=True)
        return False


@blp.route("")
class Health(MethodView):
    @blp.response(200, HealthSchema, description="Todos los servicios disponibles.")
    @blp.alt_response(503, schema=HealthSchema, description="Algún servicio no disponible.")
    def get(self):
        """Estado de salud de la API"""
        services = {
            "postgres": SERVICE_UP if check_postgres() else SERVICE_DOWN,
            "mongodb": SERVICE_UP if check_mongodb() else SERVICE_DOWN,
        }
        healthy = all(state == SERVICE_UP for state in services.values())
        payload = {
            "status": "ok" if healthy else "degraded",
            "version": __version__,
            "services": services,
        }
        if healthy:
            return payload
        return payload, 503


class ReadyChecksSchema(ma.Schema):
    database = ma.fields.String(required=True, metadata={"enum": [SERVICE_UP, SERVICE_DOWN]})
    migrations = ma.fields.String(required=True, metadata={"enum": [SERVICE_UP, SERVICE_DOWN]})


class ReadySchema(ma.Schema):
    status = ma.fields.String(required=True, metadata={"enum": ["ready", "not_ready"]})
    checks = ma.fields.Nested(ReadyChecksSchema, required=True)


@lru_cache(maxsize=4)
def _migration_heads(directory: str) -> frozenset[str]:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config()
    config.set_main_option("script_location", directory)
    return frozenset(ScriptDirectory.from_config(config).get_heads())


def check_migrations() -> bool:
    """True if the database is at the Alembic head.

    The production application role has no access to ``alembic_version`` (hardening): in that case
    the check falls back to verifying that every table of the models exists."""
    try:
        heads = _migration_heads(str(Path(current_app.root_path).parent / "migrations"))
        try:
            rows = db.session.execute(text("SELECT version_num FROM alembic_version")).scalars()
            return frozenset(rows) == heads
        except DBAPIError as exc:
            db.session.rollback()
            if getattr(exc.orig, "sqlstate", None) != "42501":  # insufficient_privilege
                raise
            existing = set(sa.inspect(db.engine).get_table_names())
            return set(db.metadata.tables) <= existing
    except Exception:
        current_app.logger.warning("Readiness: migrations check failed", exc_info=True)
        db.session.rollback()
        return False


@blp.route("/ready")
class Ready(MethodView):
    @blp.response(200, ReadySchema, description="Base de datos disponible y migraciones al head.")
    @blp.alt_response(503, schema=ReadySchema, description="No listo (sin detalles internos).")
    def get(self):
        """Readiness: PostgreSQL responde y las migraciones están aplicadas"""
        database = check_postgres()
        migrations = database and check_migrations()
        checks = {
            "database": SERVICE_UP if database else SERVICE_DOWN,
            "migrations": SERVICE_UP if migrations else SERVICE_DOWN,
        }
        if database and migrations:
            return {"status": "ready", "checks": checks}
        return {"status": "not_ready", "checks": checks}, 503
