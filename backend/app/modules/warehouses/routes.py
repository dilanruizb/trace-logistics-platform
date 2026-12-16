"""Warehouse (/api/v1/warehouses) and location (/api/v1/locations) endpoints.

No business logic here: see services.
"""

from __future__ import annotations

import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.warehouses import services
from app.modules.warehouses.schemas import (
    LocationCreateSchema,
    LocationListQuerySchema,
    LocationNodeSchema,
    LocationPageSchema,
    LocationSchema,
    LocationUpdateSchema,
    WarehouseCreateSchema,
    WarehouseListQuerySchema,
    WarehousePageSchema,
    WarehouseSchema,
    WarehouseUpdateSchema,
)

blp = Blueprint("warehouses", __name__, description="Depósitos (solo usuarios internos).")
locations_blp = Blueprint(
    "locations", __name__, description="Ubicaciones de los depósitos (solo usuarios internos)."
)

READ = services.READ
MANAGE = services.MANAGE


@blp.route("")
class Warehouses(MethodView):
    @require_permission(READ)
    @blp.arguments(WarehouseListQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, WarehousePageSchema)
    def get(self, args):
        """Listar depósitos"""
        return services.list_warehouses(current_auth(), args)

    @require_permission(MANAGE)
    @blp.arguments(WarehouseCreateSchema)
    @blp.response(201, WarehouseSchema)
    def post(self, data):
        """Crear depósito (código único, en mayúsculas)"""
        return services.create_warehouse(current_auth(), data)


@blp.route("/<uuid:warehouse_id>")
class WarehouseById(MethodView):
    @require_permission(READ)
    @blp.response(200, WarehouseSchema)
    def get(self, warehouse_id):
        """Detalle de depósito"""
        return services.get_warehouse(current_auth(), warehouse_id)

    @require_permission(MANAGE)
    @blp.arguments(WarehouseUpdateSchema)
    @blp.response(200, WarehouseSchema)
    def patch(self, data, warehouse_id):
        """Modificar depósito (el código no cambia)"""
        return services.update_warehouse(current_auth(), warehouse_id, data)


@blp.route("/<uuid:warehouse_id>/disable")
class WarehouseDisable(MethodView):
    @require_permission(MANAGE)
    @blp.response(200, WarehouseSchema)
    def post(self, warehouse_id):
        """Desactivar depósito (409 warehouse_has_stock si tiene existencia)"""
        return services.set_warehouse_active(current_auth(), warehouse_id, False)


@blp.route("/<uuid:warehouse_id>/enable")
class WarehouseEnable(MethodView):
    @require_permission(MANAGE)
    @blp.response(200, WarehouseSchema)
    def post(self, warehouse_id):
        """Reactivar depósito"""
        return services.set_warehouse_active(current_auth(), warehouse_id, True)


@blp.route("/<uuid:warehouse_id>/locations/tree")
class WarehouseLocationTree(MethodView):
    @require_permission(READ)
    @blp.response(200, LocationNodeSchema(many=True))
    def get(self, warehouse_id):
        """Árbol de ubicaciones del depósito"""
        return services.location_tree(current_auth(), warehouse_id)


@locations_blp.route("")
class Locations(MethodView):
    @require_permission(READ)
    @locations_blp.arguments(LocationListQuerySchema, location="query", unknown=ma.RAISE)
    @locations_blp.response(200, LocationPageSchema)
    def get(self, args):
        """Listar ubicaciones"""
        return services.list_locations(current_auth(), args)

    @require_permission(MANAGE)
    @locations_blp.arguments(LocationCreateSchema)
    @locations_blp.response(201, LocationSchema)
    def post(self, data):
        """Crear ubicación"""
        return services.create_location(current_auth(), data)


@locations_blp.route("/<uuid:location_id>")
class LocationById(MethodView):
    @require_permission(READ)
    @locations_blp.response(200, LocationSchema)
    def get(self, location_id):
        """Detalle de ubicación"""
        return services.get_location(current_auth(), location_id)

    @require_permission(MANAGE)
    @locations_blp.arguments(LocationUpdateSchema)
    @locations_blp.response(200, LocationSchema)
    def patch(self, data, location_id):
        """Modificar nombre, cliente dedicado, capacidades o bloqueo"""
        return services.update_location(current_auth(), location_id, data)


@locations_blp.route("/<uuid:location_id>/disable")
class LocationDisable(MethodView):
    @require_permission(MANAGE)
    @locations_blp.response(200, LocationSchema)
    def post(self, location_id):
        """Desactivar ubicación (sin existencias ni hijas activas)"""
        return services.set_location_active(current_auth(), location_id, False)


@locations_blp.route("/<uuid:location_id>/enable")
class LocationEnable(MethodView):
    @require_permission(MANAGE)
    @locations_blp.response(200, LocationSchema)
    def post(self, location_id):
        """Reactivar ubicación"""
        return services.set_location_active(current_auth(), location_id, True)
