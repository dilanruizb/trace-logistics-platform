"""Customer endpoints (/api/v1/customers). No business logic here: see services."""

from __future__ import annotations

import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.customers import services
from app.modules.customers.schemas import (
    ContactCreateSchema,
    ContactListQuerySchema,
    ContactSchema,
    ContactUpdateSchema,
    CustomerCreateSchema,
    CustomerListQuerySchema,
    CustomerPageSchema,
    CustomerSchema,
    CustomerUpdateSchema,
)

blp = Blueprint("customers", __name__, description="Clientes comerciales.")


@blp.route("")
class Customers(MethodView):
    @require_permission("customers.read")
    @blp.arguments(CustomerListQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, CustomerPageSchema)
    def get(self, args):
        """Listar clientes (un usuario externo solo ve el suyo)"""
        return services.list_customers(current_auth(), args)

    @require_permission("customers.create")
    @blp.arguments(CustomerCreateSchema)
    @blp.response(201, CustomerSchema)
    def post(self, data):
        """Crear cliente (requiere alcance global)"""
        return services.create_customer(current_auth(), data)


@blp.route("/<uuid:customer_id>")
class CustomerById(MethodView):
    @require_permission("customers.read")
    @blp.response(200, CustomerSchema)
    def get(self, customer_id):
        """Detalle de cliente"""
        return services.get_customer(current_auth(), customer_id)

    @require_permission("customers.update")
    @blp.arguments(CustomerUpdateSchema)
    @blp.response(200, CustomerSchema)
    def patch(self, data, customer_id):
        """Actualizar cliente"""
        return services.update_customer(current_auth(), customer_id, data)


@blp.route("/<uuid:customer_id>/disable")
class CustomerDisable(MethodView):
    @require_permission("customers.disable")
    @blp.response(200, CustomerSchema)
    def post(self, customer_id):
        """Desactivar cliente (revoca las sesiones de sus usuarios)"""
        return services.set_customer_active(current_auth(), customer_id, False)


@blp.route("/<uuid:customer_id>/enable")
class CustomerEnable(MethodView):
    @require_permission("customers.disable")
    @blp.response(200, CustomerSchema)
    def post(self, customer_id):
        """Reactivar cliente"""
        return services.set_customer_active(current_auth(), customer_id, True)


@blp.route("/<uuid:customer_id>/contacts")
class CustomerContacts(MethodView):
    @require_permission("customers.read")
    @blp.arguments(ContactListQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, ContactSchema(many=True))
    def get(self, args, customer_id):
        """Contactos del cliente"""
        return services.list_contacts(current_auth(), customer_id, args)

    @require_permission("customers.update")
    @blp.arguments(ContactCreateSchema)
    @blp.response(201, ContactSchema)
    def post(self, data, customer_id):
        """Agregar contacto (marcarlo principal desmarca al anterior)"""
        return services.create_contact(current_auth(), customer_id, data)


@blp.route("/<uuid:customer_id>/contacts/<uuid:contact_id>")
class CustomerContactById(MethodView):
    @require_permission("customers.update")
    @blp.arguments(ContactUpdateSchema)
    @blp.response(200, ContactSchema)
    def patch(self, data, customer_id, contact_id):
        """Modificar, activar o desactivar un contacto"""
        return services.update_contact(current_auth(), customer_id, contact_id, data)
