"""Category endpoints (/api/v1/categories). No business logic here: see services."""

from __future__ import annotations

import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.categories import services
from app.modules.categories.schemas import (
    CategoryCreateSchema,
    CategoryListQuerySchema,
    CategoryNodeSchema,
    CategoryPageSchema,
    CategorySchema,
    CategoryTreeQuerySchema,
    CategoryUpdateSchema,
)

blp = Blueprint(
    "categories", __name__, description="Categorías de productos (generales y por cliente)."
)


@blp.route("")
class Categories(MethodView):
    @require_permission("products.read")
    @blp.arguments(CategoryListQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, CategoryPageSchema)
    def get(self, args):
        """Listar categorías (generales + las de los clientes del alcance)"""
        return services.list_categories(current_auth(), args)

    @require_permission("categories.manage")
    @blp.arguments(CategoryCreateSchema)
    @blp.response(201, CategorySchema)
    def post(self, data):
        """Crear categoría (customer_id null = general, requiere alcance global)"""
        return services.create_category(current_auth(), data)


@blp.route("/tree")
class CategoryTree(MethodView):
    @require_permission("products.read")
    @blp.arguments(CategoryTreeQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, CategoryNodeSchema(many=True))
    def get(self, args):
        """Árbol de categorías visibles"""
        return services.category_tree(current_auth(), args)


@blp.route("/<uuid:category_id>")
class CategoryById(MethodView):
    @require_permission("products.read")
    @blp.response(200, CategorySchema)
    def get(self, category_id):
        """Detalle de categoría"""
        return services.get_category(current_auth(), category_id)

    @require_permission("categories.manage")
    @blp.arguments(CategoryUpdateSchema)
    @blp.response(200, CategorySchema)
    def patch(self, data, category_id):
        """Modificar nombre, descripción o categoría padre (sin ciclos)"""
        return services.update_category(current_auth(), category_id, data)


@blp.route("/<uuid:category_id>/disable")
class CategoryDisable(MethodView):
    @require_permission("categories.manage")
    @blp.response(200, CategorySchema)
    def post(self, category_id):
        """Desactivar categoría (sin subcategorías activas)"""
        return services.set_category_active(current_auth(), category_id, False)


@blp.route("/<uuid:category_id>/enable")
class CategoryEnable(MethodView):
    @require_permission("categories.manage")
    @blp.response(200, CategorySchema)
    def post(self, category_id):
        """Reactivar categoría (con el padre activo)"""
        return services.set_category_active(current_auth(), category_id, True)
