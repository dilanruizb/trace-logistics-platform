"""Lot (/api/v1/lots) and serial number (/api/v1/serials) endpoints."""

from __future__ import annotations

import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.lots import services
from app.modules.lots.schemas import (
    LotCreateSchema,
    LotListQuerySchema,
    LotPageSchema,
    LotSchema,
    LotUpdateSchema,
    SerialCreateSchema,
    SerialListQuerySchema,
    SerialPageSchema,
    SerialSchema,
    SerialUpdateSchema,
)

blp = Blueprint("lots", __name__, description="Lotes de productos.")
serials_blp = Blueprint("serials", __name__, description="Números de serie de productos.")


@blp.route("")
class Lots(MethodView):
    @require_permission("products.read")
    @blp.arguments(LotListQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, LotPageSchema)
    def get(self, args):
        """Listar lotes"""
        return services.list_lots(current_auth(), args)

    @require_permission("lots.manage")
    @blp.arguments(LotCreateSchema)
    @blp.response(201, LotSchema)
    def post(self, data):
        """Registrar lote (producto activo con seguimiento por lote)"""
        return services.create_lot(current_auth(), data)


@blp.route("/<uuid:lot_id>")
class LotById(MethodView):
    @require_permission("products.read")
    @blp.response(200, LotSchema)
    def get(self, lot_id):
        """Detalle de lote"""
        return services.get_lot(current_auth(), lot_id)

    @require_permission("lots.manage")
    @blp.arguments(LotUpdateSchema)
    @blp.response(200, LotSchema)
    def patch(self, data, lot_id):
        """Modificar fechas, estado u observaciones del lote"""
        return services.update_lot(current_auth(), lot_id, data)


@serials_blp.route("")
class Serials(MethodView):
    @require_permission("products.read")
    @serials_blp.arguments(SerialListQuerySchema, location="query", unknown=ma.RAISE)
    @serials_blp.response(200, SerialPageSchema)
    def get(self, args):
        """Listar números de serie"""
        return services.list_serials(current_auth(), args)

    @require_permission("lots.manage")
    @serials_blp.arguments(SerialCreateSchema)
    @serials_blp.response(201, SerialSchema)
    def post(self, data):
        """Registrar número de serie (producto activo con seguimiento por serie)"""
        return services.create_serial(current_auth(), data)


@serials_blp.route("/<uuid:serial_id>")
class SerialById(MethodView):
    @require_permission("products.read")
    @serials_blp.response(200, SerialSchema)
    def get(self, serial_id):
        """Detalle de número de serie"""
        return services.get_serial(current_auth(), serial_id)

    @require_permission("lots.manage")
    @serials_blp.arguments(SerialUpdateSchema)
    @serials_blp.response(200, SerialSchema)
    def patch(self, data, serial_id):
        """Modificar estado u observaciones del número de serie"""
        return services.update_serial(current_auth(), serial_id, data)
