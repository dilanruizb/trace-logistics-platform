"""Role and permission endpoints (/api/v1/roles, /api/v1/permissions)."""

from __future__ import annotations

from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.roles import services
from app.modules.roles.schemas import (
    PermissionSchema,
    RoleCreateSchema,
    RolePermissionsSchema,
    RoleSchema,
)

blp = Blueprint("roles", __name__, description="Roles y permisos.")
permissions_blp = Blueprint("permissions", __name__, description="Catálogo de permisos.")


@blp.route("")
class Roles(MethodView):
    @require_permission("roles.read")
    @blp.response(200, RoleSchema(many=True))
    def get(self):
        """Listar roles con sus permisos"""
        return services.list_roles()

    @require_permission("roles.manage")
    @blp.arguments(RoleCreateSchema)
    @blp.response(201, RoleSchema)
    def post(self, data):
        """Crear rol"""
        return services.create_role(current_auth(), data)


@blp.route("/<int:role_id>/permissions")
class RolePermissions(MethodView):
    @require_permission("roles.manage")
    @blp.arguments(RolePermissionsSchema)
    @blp.response(200, RoleSchema)
    def put(self, data, role_id):
        """Reemplazar los permisos de un rol"""
        return services.set_role_permissions(current_auth(), role_id, data["permission_codes"])


@permissions_blp.route("")
class Permissions(MethodView):
    @require_permission("roles.read")
    @permissions_blp.response(200, PermissionSchema(many=True))
    def get(self):
        """Listar permisos"""
        return services.list_permissions()
