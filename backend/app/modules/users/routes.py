"""User endpoints (/api/v1/users). No business logic here: see services."""

from __future__ import annotations

import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.users import services
from app.modules.users.schemas import (
    RoleAssignmentCreateSchema,
    RoleAssignmentSchema,
    UserCreateSchema,
    UserDetailSchema,
    UserListQuerySchema,
    UserPageSchema,
    UserUpdateSchema,
)

blp = Blueprint("users", __name__, description="Usuarios y asignación de roles.")


@blp.route("")
class Users(MethodView):
    @require_permission("users.read")
    @blp.arguments(UserListQuerySchema, location="query", unknown=ma.RAISE)
    @blp.response(200, UserPageSchema)
    def get(self, args):
        """Listar usuarios (filtrado por alcance de cliente)"""
        return services.list_users(current_auth(), args)

    @require_permission("users.create")
    @blp.arguments(UserCreateSchema)
    @blp.response(201, UserDetailSchema)
    def post(self, data):
        """Crear usuario"""
        return services.create_user(current_auth(), data)


@blp.route("/<uuid:user_id>")
class UserById(MethodView):
    @require_permission("users.read")
    @blp.response(200, UserDetailSchema)
    def get(self, user_id):
        """Detalle de usuario"""
        return services.get_user(current_auth(), user_id)

    @require_permission("users.update")
    @blp.arguments(UserUpdateSchema)
    @blp.response(200, UserDetailSchema)
    def patch(self, data, user_id):
        """Actualizar datos de usuario"""
        return services.update_user(current_auth(), user_id, data)


@blp.route("/<uuid:user_id>/disable")
class UserDisable(MethodView):
    @require_permission("users.disable")
    @blp.response(200, UserDetailSchema)
    def post(self, user_id):
        """Desactivar usuario (revoca sus sesiones)"""
        return services.set_user_active(current_auth(), user_id, False)


@blp.route("/<uuid:user_id>/enable")
class UserEnable(MethodView):
    @require_permission("users.disable")
    @blp.response(200, UserDetailSchema)
    def post(self, user_id):
        """Reactivar usuario"""
        return services.set_user_active(current_auth(), user_id, True)


@blp.route("/<uuid:user_id>/roles")
class UserRoles(MethodView):
    @require_permission("roles.assign")
    @blp.arguments(RoleAssignmentCreateSchema)
    @blp.response(201, RoleAssignmentSchema)
    def post(self, data, user_id):
        """Asignar rol a un usuario"""
        return services.assign_role(current_auth(), user_id, data)


@blp.route("/<uuid:user_id>/roles/<int:assignment_id>")
class UserRoleById(MethodView):
    @require_permission("roles.assign")
    @blp.response(204)
    def delete(self, user_id, assignment_id):
        """Quitar una asignación de rol"""
        services.unassign_role(current_auth(), user_id, assignment_id)
