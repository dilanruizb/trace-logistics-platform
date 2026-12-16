"""Picking order (/api/v1/picking-orders, POST /api/v1/orders/{id}/picking-orders) and picking
difference (/api/v1/picking-differences) endpoints. Internal users only. No business logic here:
see services."""

from __future__ import annotations

import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.core.schemas import UserRefSchema
from app.modules.picking import services
from app.modules.picking.schemas import (
    AssignSchema,
    DifferenceListQuerySchema,
    DifferenceReviewSchema,
    PickConfirmSchema,
    PickingCancelSchema,
    PickingDifferencePageSchema,
    PickingDifferenceSchema,
    PickingListQuerySchema,
    PickingOrderCreateSchema,
    PickingOrderPageSchema,
    PickingOrderSchema,
)

READ, MANAGE, EXECUTE = services.READ, services.MANAGE, services.EXECUTE
ORDERS_MANAGE = services.ORDERS_MANAGE

order_picking_blp = Blueprint(
    "order_picking", __name__, description="Generación de órdenes de preparación de un pedido."
)
picking_blp = Blueprint("picking_orders", __name__, description="Órdenes de preparación (picking).")
differences_blp = Blueprint(
    "picking_differences", __name__, description="Diferencias registradas al preparar pedidos."
)


@order_picking_blp.route("/<uuid:order_id>/picking-orders")
class OrderPickingOrders(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @order_picking_blp.arguments(PickingOrderCreateSchema)
    @order_picking_blp.response(201, PickingOrderSchema)
    def post(self, data, order_id):
        """Crear orden de preparación con lo reservado y no preparado"""
        return services.create_picking(current_auth(), order_id, data)


@picking_blp.route("")
class PickingOrders(MethodView):
    @require_permission(READ, internal_only=True)
    @picking_blp.arguments(PickingListQuerySchema, location="query", unknown=ma.RAISE)
    @picking_blp.response(200, PickingOrderPageSchema)
    def get(self, args):
        """Listar órdenes de preparación"""
        return services.list_pickings(current_auth(), args)


@picking_blp.route("/<uuid:picking_id>")
class PickingOrderById(MethodView):
    @require_permission(READ, internal_only=True)
    @picking_blp.response(200, PickingOrderSchema)
    def get(self, picking_id):
        """Detalle de orden de preparación"""
        return services.get_picking(current_auth(), picking_id)


@picking_blp.route("/<uuid:picking_id>/assignable-users")
class PickingAssignableUsers(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @picking_blp.response(200, UserRefSchema(many=True))
    def get(self, picking_id):
        """Usuarios internos que pueden preparar pedidos del cliente"""
        return services.assignable_users(current_auth(), picking_id)


@picking_blp.route("/<uuid:picking_id>/assign")
class PickingAssign(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @picking_blp.arguments(AssignSchema)
    @picking_blp.response(200, PickingOrderSchema)
    def post(self, data, picking_id):
        """Asignar preparador"""
        return services.assign_picking(current_auth(), picking_id, data)


@picking_blp.route("/<uuid:picking_id>/start")
class PickingStart(MethodView):
    @require_permission(EXECUTE, internal_only=True)
    @picking_blp.response(200, PickingOrderSchema)
    def post(self, picking_id):
        """Iniciar la preparación"""
        return services.start_picking(current_auth(), picking_id)


@picking_blp.route("/<uuid:picking_id>/lines/<uuid:line_id>/confirm")
class PickingLineConfirm(MethodView):
    @require_permission(EXECUTE, internal_only=True)
    @picking_blp.arguments(PickConfirmSchema)
    @picking_blp.response(200, PickingOrderSchema)
    def post(self, data, picking_id, line_id):
        """Confirmar línea (mueve lo recogido a despacho; registra la diferencia si falta)"""
        return services.confirm_line(current_auth(), picking_id, line_id, data)


@picking_blp.route("/<uuid:picking_id>/complete")
class PickingComplete(MethodView):
    @require_permission(EXECUTE, internal_only=True)
    @picking_blp.response(200, PickingOrderSchema)
    def post(self, picking_id):
        """Completar (todas las líneas confirmadas)"""
        return services.complete_picking(current_auth(), picking_id)


@picking_blp.route("/<uuid:picking_id>/cancel")
class PickingCancel(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @picking_blp.arguments(PickingCancelSchema)
    @picking_blp.response(200, PickingOrderSchema)
    def post(self, data, picking_id):
        """Cancelar (las líneas pendientes siguen reservadas en su ubicación)"""
        return services.cancel_picking(current_auth(), picking_id, data)


@differences_blp.route("")
class PickingDifferences(MethodView):
    @require_permission(READ, internal_only=True)
    @differences_blp.arguments(DifferenceListQuerySchema, location="query", unknown=ma.RAISE)
    @differences_blp.response(200, PickingDifferencePageSchema)
    def get(self, args):
        """Listar diferencias de picking"""
        return services.list_differences(current_auth(), args)


@differences_blp.route("/<uuid:difference_id>/review")
class PickingDifferenceReview(MethodView):
    @require_permission(ORDERS_MANAGE, internal_only=True)
    @differences_blp.arguments(DifferenceReviewSchema)
    @differences_blp.response(200, PickingDifferenceSchema)
    def post(self, data, difference_id):
        """Marcar la diferencia como revisada"""
        return services.review_difference(current_auth(), difference_id, data)
