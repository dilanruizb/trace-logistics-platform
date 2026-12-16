"""Product and identifier endpoints. No business logic here: see services."""

from __future__ import annotations

import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.products import services
from app.modules.products.schemas import (
    IdentifierCreateSchema,
    IdentifierListQuerySchema,
    IdentifierSchema,
    IdentifierUpdateSchema,
    LookupQuerySchema,
    LookupResultSchema,
    ProductCreateSchema,
    ProductListQuerySchema,
    ProductPageSchema,
    ProductSchema,
    ProductTransferSchema,
    ProductUpdateSchema,
)

blp = Blueprint("products", __name__, description="Productos de los clientes.")
identifiers_blp = Blueprint(
    "identifiers", __name__, description="Identificadores de productos y búsqueda por código."
)


@blp.route("")
class Products(MethodView):
    @require_permission("products.read")
    @blp.arguments(ProductListQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, ProductPageSchema)
    def get(self, args):
        """Listar productos del alcance"""
        return services.list_products(current_auth(), args)

    @require_permission("products.create")
    @blp.arguments(ProductCreateSchema)
    @blp.response(201, ProductSchema)
    def post(self, data):
        """Crear producto (SKU único por cliente)"""
        return services.create_product(current_auth(), data)


@blp.route("/<uuid:product_id>")
class ProductById(MethodView):
    @require_permission("products.read")
    @blp.response(200, ProductSchema)
    def get(self, product_id):
        """Detalle de producto"""
        return services.get_product(current_auth(), product_id)

    @require_permission("products.update")
    @blp.arguments(ProductUpdateSchema)
    @blp.response(200, ProductSchema)
    def patch(self, data, product_id):
        """Modificar producto (no cambia SKU ni cliente propietario)"""
        return services.update_product(current_auth(), product_id, data)


@blp.route("/<uuid:product_id>/disable")
class ProductDisable(MethodView):
    @require_permission("products.disable")
    @blp.response(200, ProductSchema)
    def post(self, product_id):
        """Desactivar producto (no admite nuevas operaciones)"""
        return services.set_product_active(current_auth(), product_id, False)


@blp.route("/<uuid:product_id>/enable")
class ProductEnable(MethodView):
    @require_permission("products.disable")
    @blp.response(200, ProductSchema)
    def post(self, product_id):
        """Reactivar producto"""
        return services.set_product_active(current_auth(), product_id, True)


@blp.route("/<uuid:product_id>/transfer-owner")
class ProductTransfer(MethodView):
    @require_permission("products.transfer_owner")
    @blp.arguments(ProductTransferSchema)
    @blp.response(200, ProductSchema)
    def post(self, data, product_id):
        """Transferir el producto a otro cliente (procedimiento controlado y auditado)"""
        return services.transfer_owner(current_auth(), product_id, data)


@blp.route("/<uuid:product_id>/identifiers")
class ProductIdentifiers(MethodView):
    @require_permission("products.read")
    @blp.arguments(IdentifierListQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, IdentifierSchema(many=True))
    def get(self, args, product_id):
        """Identificadores del producto"""
        return services.list_identifiers(current_auth(), product_id, args)

    @require_permission("identifiers.manage")
    @blp.arguments(IdentifierCreateSchema)
    @blp.response(201, IdentifierSchema)
    def post(self, data, product_id):
        """Registrar código de barras, código interno o QR (QR e interno se generan)"""
        return services.create_identifier(current_auth(), product_id, data)


@identifiers_blp.route("/lookup")
class IdentifierLookup(MethodView):
    @require_permission("products.read")
    @identifiers_blp.arguments(LookupQuerySchema, location="query", unknown=ma.RAISE)
    @identifiers_blp.response(200, LookupResultSchema)
    def get(self, args):
        """Buscar por código escaneado (identificador, SKU, código interno, lote o serie)"""
        return services.lookup(current_auth(), args)


@identifiers_blp.route("/<uuid:identifier_id>")
class IdentifierById(MethodView):
    @require_permission("identifiers.manage")
    @identifiers_blp.arguments(IdentifierUpdateSchema)
    @identifiers_blp.response(200, IdentifierSchema)
    def patch(self, data, identifier_id):
        """Marcar principal, activar/desactivar o anotar un identificador"""
        return services.update_identifier(current_auth(), identifier_id, data)
