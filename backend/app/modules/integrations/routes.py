"""Outbound integration endpoints (``integrations.manage``, internal users). No business logic."""

from __future__ import annotations

import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.integrations import services
from app.modules.integrations.schemas import (
    DeliveryListQuerySchema,
    EndpointCreateSchema,
    EndpointListQuerySchema,
    EndpointPageSchema,
    EndpointUpdateSchema,
    IntegrationDeliveryPageSchema,
    IntegrationDeliverySchema,
    IntegrationEndpointSchema,
    IntegrationStatusSchema,
    IntegrationTestResultSchema,
    StatusQuerySchema,
)

MANAGE = services.MANAGE

blp = Blueprint(
    "outbound_integrations",
    __name__,
    description="Integraciones salientes: webhooks por cliente, entregas y estado de canales.",
)


@blp.route("/endpoints")
class Endpoints(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @blp.arguments(EndpointListQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, EndpointPageSchema)
    def get(self, args):
        """Listar endpoints de webhook"""
        return services.list_endpoints(current_auth(), args)

    @require_permission(MANAGE, internal_only=True)
    @blp.arguments(EndpointCreateSchema)
    @blp.response(201, IntegrationEndpointSchema)
    def post(self, data):
        """Crear un endpoint (https en producción, sin hosts privados, secret_env definido)"""
        return services.create_endpoint(current_auth(), data)


@blp.route("/endpoints/<uuid:endpoint_id>")
class EndpointById(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @blp.response(200, IntegrationEndpointSchema)
    def get(self, endpoint_id):
        """Detalle de un endpoint"""
        return services.get_endpoint(current_auth(), endpoint_id)

    @require_permission(MANAGE, internal_only=True)
    @blp.arguments(EndpointUpdateSchema)
    @blp.response(200, IntegrationEndpointSchema)
    def patch(self, data, endpoint_id):
        """Modificar o desactivar un endpoint (no se borra)"""
        return services.update_endpoint(current_auth(), endpoint_id, data)


@blp.route("/endpoints/<uuid:endpoint_id>/test")
class EndpointTest(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @blp.response(200, IntegrationTestResultSchema)
    def post(self, endpoint_id):
        """Enviar un evento `ping` firmado real; devuelve el resultado real de la llamada"""
        return services.test_endpoint(current_auth(), endpoint_id)


@blp.route("/deliveries")
class Deliveries(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @blp.arguments(DeliveryListQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, IntegrationDeliveryPageSchema)
    def get(self, args):
        """Listar entregas de webhook (estado, intentos, último error)"""
        return services.list_deliveries(current_auth(), args)


@blp.route("/deliveries/<uuid:delivery_id>/retry")
class DeliveryRetry(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @blp.response(200, IntegrationDeliverySchema)
    def post(self, delivery_id):
        """Reintentar una entrega FAILED (409 delivery_not_retryable en otro estado)"""
        return services.retry_delivery(current_auth(), delivery_id)


@blp.route("/status")
class IntegrationStatus(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @blp.arguments(StatusQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, IntegrationStatusSchema)
    def get(self, args):
        """Estado de los canales: SMTP configurado o no, endpoints activos, pendientes"""
        return services.status(current_auth(), args)
