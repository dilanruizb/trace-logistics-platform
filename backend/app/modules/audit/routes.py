"""Audit endpoints (``/api/v1/audit``): read-only, internal users only. No business logic here."""

from __future__ import annotations

import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.audit import services
from app.modules.audit.schemas import (
    AuditEntityQuerySchema,
    AuditEntityTypeListSchema,
    AuditEventDetailPageSchema,
    AuditEventDetailSchema,
    AuditEventListQuerySchema,
    AuditEventPageSchema,
    AuditIntegrityQuerySchema,
    AuditIntegritySchema,
)

blp = Blueprint(
    "audit", __name__, description="Auditoría: registro inmutable de cambios (solo lectura)."
)


@blp.route("/events")
class AuditEvents(MethodView):
    @require_permission(services.READ, internal_only=True)
    @blp.arguments(AuditEventListQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, AuditEventPageSchema)
    def get(self, args):
        """Listar eventos de auditoría (más recientes primero; sin `changes`)"""
        return services.list_events(current_auth(), args)


@blp.route("/events/<uuid:audit_id>")
class AuditEventById(MethodView):
    @require_permission(services.READ, internal_only=True)
    @blp.response(200, AuditEventDetailSchema)
    @blp.alt_response(404, description="not_found")
    def get(self, audit_id):
        """Detalle de un evento con `changes` y cadena de hashes"""
        return services.get_event(current_auth(), audit_id)


@blp.route("/entities/<string:entity_type>/<uuid:entity_id>")
class AuditEntityHistory(MethodView):
    @require_permission(services.READ, internal_only=True)
    @blp.arguments(AuditEntityQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, AuditEventDetailPageSchema)
    @blp.alt_response(422, description="invalid_entity_type")
    def get(self, args, entity_type, entity_id):
        """Historial cronológico de una entidad (más antiguo primero)"""
        return services.entity_history(current_auth(), entity_type, entity_id, args)


@blp.route("/integrity")
class AuditIntegrity(MethodView):
    @require_permission(services.VERIFY, internal_only=True)
    @blp.arguments(AuditIntegrityQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, AuditIntegritySchema)
    def get(self, args):
        """Verificar la cadena de hashes (de una entidad o de las últimas `last` filas)"""
        return services.integrity(current_auth(), args)


@blp.route("/entity-types")
class AuditEntityTypes(MethodView):
    @require_permission(services.READ, internal_only=True)
    @blp.response(200, AuditEntityTypeListSchema)
    def get(self):
        """Catálogo de tipos de entidad auditados"""
        return services.list_entity_types(current_auth())
