"""Health check endpoint: reports API status and connectivity to PostgreSQL and MongoDB."""

from __future__ import annotations

import marshmallow as ma
from flask import current_app
from flask.views import MethodView
from flask_smorest import Blueprint
from sqlalchemy import text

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
