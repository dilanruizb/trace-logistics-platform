"""Approval decisions (/api/v1/requests/{id}/approve|reject), pending approvals
(/api/v1/approvals) and approval policies (/api/v1/approval-policies) endpoints. No business logic
here: see services."""

from __future__ import annotations

import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.approvals import services
from app.modules.approvals.schemas import (
    ApproveSchema,
    PendingQuerySchema,
    PolicyCreateSchema,
    PolicyListQuerySchema,
    PolicyPageSchema,
    PolicySchema,
    PolicyUpdateSchema,
    RejectSchema,
)
from app.modules.orders.schemas import RequestPageSchema, RequestSchema

DECIDE, MANAGE = services.DECIDE, services.MANAGE

decisions_blp = Blueprint(
    "request_decisions", __name__, description="Aprobación y rechazo de solicitudes."
)
approvals_blp = Blueprint(
    "approvals", __name__, description="Solicitudes pendientes de aprobación."
)
policies_blp = Blueprint(
    "approval_policies", __name__, description="Políticas de aprobación de solicitudes."
)


# --------------------------------------------------------------------------- decisions
@decisions_blp.route("/<uuid:request_id>/approve")
class RequestApprove(MethodView):
    @require_permission(DECIDE, internal_only=True)
    @decisions_blp.arguments(ApproveSchema)
    @decisions_blp.response(200, RequestSchema)
    def post(self, data, request_id):
        """Aprobar (con las aprobaciones completas se convierte en pedido u orden de recepción)"""
        return services.approve_request(current_auth(), request_id, data)


@decisions_blp.route("/<uuid:request_id>/reject")
class RequestReject(MethodView):
    @require_permission(DECIDE, internal_only=True)
    @decisions_blp.arguments(RejectSchema)
    @decisions_blp.response(200, RequestSchema)
    def post(self, data, request_id):
        """Rechazar (terminal)"""
        return services.reject_request(current_auth(), request_id, data)


@approvals_blp.route("/pending")
class PendingApprovals(MethodView):
    @require_permission(DECIDE, internal_only=True)
    @approvals_blp.arguments(PendingQuerySchema, location="query", unknown=ma.RAISE)
    @approvals_blp.response(200, RequestPageSchema)
    def get(self, args):
        """Solicitudes que el usuario puede decidir"""
        return services.list_pending(current_auth(), args)


# --------------------------------------------------------------------------- policies
@policies_blp.route("")
class Policies(MethodView):
    @require_permission(internal_only=True)
    @policies_blp.arguments(PolicyListQuerySchema, location="query", unknown=ma.RAISE)
    @policies_blp.response(200, PolicyPageSchema)
    @policies_blp.doc(description="Permisos requeridos: `approvals.manage` o `approvals.decide`.")
    def get(self, args):
        """Listar políticas de aprobación"""
        return services.list_policies(current_auth(), args)

    @require_permission(MANAGE, internal_only=True)
    @policies_blp.arguments(PolicyCreateSchema)
    @policies_blp.response(201, PolicySchema)
    def post(self, data):
        """Crear política"""
        return services.create_policy(current_auth(), data)


@policies_blp.route("/<uuid:policy_id>")
class PolicyById(MethodView):
    @require_permission(internal_only=True)
    @policies_blp.response(200, PolicySchema)
    @policies_blp.doc(description="Permisos requeridos: `approvals.manage` o `approvals.decide`.")
    def get(self, policy_id):
        """Detalle de política"""
        return services.get_policy(current_auth(), policy_id)

    @require_permission(MANAGE, internal_only=True)
    @policies_blp.arguments(PolicyUpdateSchema)
    @policies_blp.response(200, PolicySchema)
    def patch(self, data, policy_id):
        """Modificar política (cliente y tipo no cambian)"""
        return services.update_policy(current_auth(), policy_id, data)


@policies_blp.route("/<uuid:policy_id>/disable")
class PolicyDisable(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @policies_blp.response(200, PolicySchema)
    def post(self, policy_id):
        """Desactivar política"""
        return services.set_policy_active(current_auth(), policy_id, False)


@policies_blp.route("/<uuid:policy_id>/enable")
class PolicyEnable(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @policies_blp.response(200, PolicySchema)
    def post(self, policy_id):
        """Activar política"""
        return services.set_policy_active(current_auth(), policy_id, True)
