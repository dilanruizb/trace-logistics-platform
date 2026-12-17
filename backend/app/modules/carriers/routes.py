"""Carrier endpoints (/api/v1/carriers). Internal users only. No business logic: see services."""

from __future__ import annotations

import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.carriers import services
from app.modules.carriers.schemas import (
    CarrierContactCreateSchema,
    CarrierContactSchema,
    CarrierContactUpdateSchema,
    CarrierCreateSchema,
    CarrierListQuerySchema,
    CarrierPageSchema,
    CarrierSchema,
    CarrierUpdateSchema,
    CoverageReplaceSchema,
    CoversQuerySchema,
    CoversSchema,
    ServiceCreateSchema,
    ServiceSchema,
    ServiceUpdateSchema,
)

READ, MANAGE = services.READ, services.MANAGE

blp = Blueprint(
    "carriers", __name__, description="Transportistas, servicios, contactos y cobertura."
)


@blp.route("")
class Carriers(MethodView):
    @require_permission(READ, internal_only=True)
    @blp.arguments(CarrierListQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, CarrierPageSchema)
    def get(self, args):
        """Listar transportistas"""
        return services.list_carriers(current_auth(), args)

    @require_permission(MANAGE, internal_only=True)
    @blp.arguments(CarrierCreateSchema)
    @blp.response(201, CarrierSchema)
    def post(self, data):
        """Crear transportista"""
        return services.create_carrier(current_auth(), data)


@blp.route("/<uuid:carrier_id>")
class CarrierById(MethodView):
    @require_permission(READ, internal_only=True)
    @blp.response(200, CarrierSchema)
    def get(self, carrier_id):
        """Detalle de transportista (servicios, contactos y cobertura)"""
        return services.get_carrier(current_auth(), carrier_id)

    @require_permission(MANAGE, internal_only=True)
    @blp.arguments(CarrierUpdateSchema)
    @blp.response(200, CarrierSchema)
    def patch(self, data, carrier_id):
        """Actualizar transportista (el código es inmutable)"""
        return services.update_carrier(current_auth(), carrier_id, data)


@blp.route("/<uuid:carrier_id>/disable")
class CarrierDisable(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @blp.response(200, CarrierSchema)
    def post(self, carrier_id):
        """Desactivar transportista (no con envíos despachados o en camino)"""
        return services.set_carrier_active(current_auth(), carrier_id, False)


@blp.route("/<uuid:carrier_id>/enable")
class CarrierEnable(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @blp.response(200, CarrierSchema)
    def post(self, carrier_id):
        """Reactivar transportista"""
        return services.set_carrier_active(current_auth(), carrier_id, True)


@blp.route("/<uuid:carrier_id>/services")
class CarrierServices(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @blp.arguments(ServiceCreateSchema)
    @blp.response(201, ServiceSchema)
    def post(self, data, carrier_id):
        """Crear servicio del transportista"""
        return services.create_service(current_auth(), carrier_id, data)


@blp.route("/<uuid:carrier_id>/services/<uuid:service_id>")
class CarrierServiceById(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @blp.arguments(ServiceUpdateSchema)
    @blp.response(200, ServiceSchema)
    def patch(self, data, carrier_id, service_id):
        """Modificar servicio (sin borrado: se desactiva con is_active)"""
        return services.update_service(current_auth(), carrier_id, service_id, data)


@blp.route("/<uuid:carrier_id>/contacts")
class CarrierContacts(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @blp.arguments(CarrierContactCreateSchema)
    @blp.response(201, CarrierContactSchema)
    def post(self, data, carrier_id):
        """Crear contacto (un solo principal)"""
        return services.create_contact(current_auth(), carrier_id, data)


@blp.route("/<uuid:carrier_id>/contacts/<uuid:contact_id>")
class CarrierContactById(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @blp.arguments(CarrierContactUpdateSchema)
    @blp.response(200, CarrierContactSchema)
    def patch(self, data, carrier_id, contact_id):
        """Modificar contacto"""
        return services.update_contact(current_auth(), carrier_id, contact_id, data)


@blp.route("/<uuid:carrier_id>/contacts/<uuid:contact_id>/remove")
class CarrierContactRemove(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @blp.response(200, CarrierSchema)
    def post(self, carrier_id, contact_id):
        """Quitar contacto (queda inactivo)"""
        return services.remove_contact(current_auth(), carrier_id, contact_id)


@blp.route("/<uuid:carrier_id>/coverage")
class CarrierCoverageReplace(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @blp.arguments(CoverageReplaceSchema)
    @blp.response(200, CarrierSchema)
    def put(self, data, carrier_id):
        """Reemplazar la cobertura completa del transportista"""
        return services.replace_coverage(current_auth(), carrier_id, data)


@blp.route("/<uuid:carrier_id>/covers")
class CarrierCovers(MethodView):
    @require_permission(READ, internal_only=True)
    @blp.arguments(CoversQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, CoversSchema)
    def get(self, args, carrier_id):
        """Verificar si el transportista cubre un destino"""
        return services.check_coverage(current_auth(), carrier_id, args)
