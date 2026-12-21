"""Traceability endpoints (``/api/v1/traceability``). No business logic here: see services."""

from __future__ import annotations

import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.traceability import services
from app.modules.traceability.schemas import (
    SearchQuerySchema,
    SearchResultSchema,
    TimelinePageSchema,
    TimelineQuerySchema,
    TrajectoryPageSchema,
    TrajectoryQuerySchema,
)

READ = services.READ

blp = Blueprint(
    "traceability",
    __name__,
    description="Trazabilidad: líneas de tiempo y trayectorias (clientes: solo lo propio).",
)


@blp.route("/timeline/<string:kind>/<uuid:entity_id>")
class Timeline(MethodView):
    @require_permission(READ)
    @blp.arguments(TimelineQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, TimelinePageSchema)
    @blp.alt_response(404, description="not_found (inexistente o fuera de alcance)")
    @blp.alt_response(422, description="invalid_timeline_kind")
    def get(self, args, kind, entity_id):
        """Línea de tiempo de un pedido, recepción o envío (`order|receipt|shipment`)"""
        return services.timeline(current_auth(), kind, entity_id, args)


@blp.route("/products/<uuid:product_id>")
class ProductTrajectory(MethodView):
    @require_permission(READ)
    @blp.arguments(TrajectoryQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, TrajectoryPageSchema)
    def get(self, args, product_id):
        """Trayectoria de un producto (eventos paginados + resumen)"""
        return services.trajectory(current_auth(), "product", product_id, args)


@blp.route("/lots/<uuid:lot_id>")
class LotTrajectory(MethodView):
    @require_permission(READ)
    @blp.arguments(TrajectoryQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, TrajectoryPageSchema)
    def get(self, args, lot_id):
        """Trayectoria de un lote"""
        return services.trajectory(current_auth(), "lot", lot_id, args)


@blp.route("/serials/<uuid:serial_id>")
class SerialTrajectory(MethodView):
    @require_permission(READ)
    @blp.arguments(TrajectoryQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, TrajectoryPageSchema)
    def get(self, args, serial_id):
        """Trayectoria de una serie"""
        return services.trajectory(current_auth(), "serial", serial_id, args)


@blp.route("/search")
class Search(MethodView):
    @require_permission(READ)
    @blp.arguments(SearchQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, SearchResultSchema)
    def get(self, args):
        """Buscar producto (SKU/código), lote, serie o número de documento dentro del alcance"""
        return services.search(current_auth(), args["q"])
