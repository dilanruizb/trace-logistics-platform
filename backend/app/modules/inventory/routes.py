"""Inventory endpoints (/api/v1/inventory). No business logic here: see services."""

from __future__ import annotations

import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.inventory import services
from app.modules.inventory.schemas import (
    AdjustmentCreateSchema,
    BalanceListQuerySchema,
    BalancePageSchema,
    IssueCreateSchema,
    MovementListQuerySchema,
    MovementPageSchema,
    MovementReverseSchema,
    MovementSchema,
    RelocationCreateSchema,
    ReservationActionSchema,
    ReservationCreateSchema,
    ReservationListQuerySchema,
    ReservationPageSchema,
    ReservationSchema,
    StatusChangeCreateSchema,
    SummaryPageSchema,
    SummaryQuerySchema,
    TransferCancelSchema,
    TransferCreateSchema,
    TransferListQuerySchema,
    TransferPageSchema,
    TransferReceiveSchema,
    TransferSchema,
)

blp = Blueprint(
    "inventory",
    __name__,
    description="Existencias, movimientos, transferencias entre depósitos y reservas.",
)

READ, MOVE, ADJUST, RESERVE = services.READ, services.MOVE, services.ADJUST, services.RESERVE


# --------------------------------------------------------------------------- balances
@blp.route("/balances")
class Balances(MethodView):
    @require_permission(READ)
    @blp.arguments(BalanceListQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, BalancePageSchema)
    def get(self, args):
        """Saldos por cliente, producto, ubicación, lote, serie y estado"""
        return services.list_balances(current_auth(), args)


@blp.route("/summary")
class Summary(MethodView):
    @require_permission(READ)
    @blp.arguments(SummaryQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, SummaryPageSchema)
    def get(self, args):
        """Resumen por cliente + producto + depósito (física, disponible, reservada...)"""
        return services.inventory_summary(current_auth(), args)


# --------------------------------------------------------------------------- movements
@blp.route("/movements")
class Movements(MethodView):
    @require_permission(READ)
    @blp.arguments(MovementListQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, MovementPageSchema)
    def get(self, args):
        """Movimientos (más nuevos primero)"""
        return services.list_movements(current_auth(), args)


@blp.route("/movements/<uuid:movement_id>")
class MovementById(MethodView):
    @require_permission(READ)
    @blp.response(200, MovementSchema)
    def get(self, movement_id):
        """Detalle de movimiento"""
        return services.get_movement(current_auth(), movement_id)


@blp.route("/movements/<uuid:movement_id>/reverse")
class MovementReverse(MethodView):
    @require_permission(MOVE)
    @blp.arguments(MovementReverseSchema)
    @blp.response(201, MovementSchema)
    def post(self, data, movement_id):
        """Revertir un movimiento (registro compensatorio REVERSAL)"""
        return services.reverse_movement(current_auth(), movement_id, data)


# --------------------------------------------------------------------------- operations
@blp.route("/relocations")
class Relocations(MethodView):
    @require_permission(MOVE)
    @blp.arguments(RelocationCreateSchema)
    @blp.response(201, MovementSchema(many=True))
    def post(self, data):
        """Cambio de ubicación dentro del depósito"""
        return services.relocate(current_auth(), data)


@blp.route("/status-changes")
class StatusChanges(MethodView):
    @require_permission(MOVE)
    @blp.arguments(StatusChangeCreateSchema)
    @blp.response(201, MovementSchema(many=True))
    def post(self, data):
        """Bloqueo, desbloqueo, inspección y liberación"""
        return services.change_status(current_auth(), data)


@blp.route("/issues")
class Issues(MethodView):
    @require_permission(MOVE)
    @blp.arguments(IssueCreateSchema)
    @blp.response(201, MovementSchema(many=True))
    def post(self, data):
        """Egreso de mercadería (no toca lo reservado)"""
        return services.issue(current_auth(), data)


@blp.route("/adjustments")
class Adjustments(MethodView):
    @require_permission(ADJUST)
    @blp.arguments(AdjustmentCreateSchema)
    @blp.response(201, MovementSchema(many=True))
    def post(self, data):
        """Ajuste de inventario (+ o -)"""
        return services.adjust(current_auth(), data)


# --------------------------------------------------------------------------- transfers
@blp.route("/transfers")
class Transfers(MethodView):
    @require_permission(READ)
    @blp.arguments(TransferListQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, TransferPageSchema)
    def get(self, args):
        """Transferencias entre depósitos"""
        return services.list_transfers(current_auth(), args)

    @require_permission(MOVE)
    @blp.arguments(TransferCreateSchema)
    @blp.response(201, TransferSchema)
    def post(self, data):
        """Despachar una transferencia (queda en tránsito)"""
        return services.create_transfer(current_auth(), data)


@blp.route("/transfers/<uuid:transfer_id>")
class TransferById(MethodView):
    @require_permission(READ)
    @blp.response(200, TransferSchema)
    def get(self, transfer_id):
        """Detalle de transferencia"""
        return services.get_transfer(current_auth(), transfer_id)


@blp.route("/transfers/<uuid:transfer_id>/receive")
class TransferReceive(MethodView):
    @require_permission(MOVE)
    @blp.arguments(TransferReceiveSchema)
    @blp.response(200, TransferSchema)
    def post(self, data, transfer_id):
        """Recibir la transferencia en el depósito destino"""
        return services.receive_transfer(current_auth(), transfer_id, data)


@blp.route("/transfers/<uuid:transfer_id>/cancel")
class TransferCancel(MethodView):
    @require_permission(MOVE)
    @blp.arguments(TransferCancelSchema)
    @blp.response(200, TransferSchema)
    def post(self, data, transfer_id):
        """Cancelar (la mercadería vuelve a las ubicaciones de origen)"""
        return services.cancel_transfer(current_auth(), transfer_id, data)


# --------------------------------------------------------------------------- reservations
@blp.route("/reservations")
class Reservations(MethodView):
    @require_permission(READ)
    @blp.arguments(ReservationListQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, ReservationPageSchema)
    def get(self, args):
        """Reservas"""
        return services.list_reservations(current_auth(), args)

    @require_permission(RESERVE)
    @blp.arguments(ReservationCreateSchema)
    @blp.response(201, ReservationSchema)
    def post(self, data):
        """Reservar existencia disponible (FEFO, sin reservas parciales)"""
        return services.create_reservation(current_auth(), data)


@blp.route("/reservations/<uuid:reservation_id>")
class ReservationById(MethodView):
    @require_permission(READ)
    @blp.response(200, ReservationSchema)
    def get(self, reservation_id):
        """Detalle de reserva"""
        return services.get_reservation(current_auth(), reservation_id)


@blp.route("/reservations/<uuid:reservation_id>/release")
class ReservationRelease(MethodView):
    @require_permission(RESERVE)
    @blp.arguments(ReservationActionSchema)
    @blp.response(200, ReservationSchema)
    def post(self, data, reservation_id):
        """Liberar la reserva"""
        return services.release_reservation(current_auth(), reservation_id, data)


@blp.route("/reservations/<uuid:reservation_id>/consume")
class ReservationConsume(MethodView):
    @require_permission(RESERVE)
    @blp.arguments(ReservationActionSchema)
    @blp.response(200, ReservationSchema)
    def post(self, data, reservation_id):
        """Consumir la reserva (egresa lo reservado)"""
        return services.consume_reservation(current_auth(), reservation_id, data)
