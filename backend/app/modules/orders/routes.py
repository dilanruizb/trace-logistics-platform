"""Operation request (/api/v1/requests), order (/api/v1/orders) and availability
(/api/v1/availability) endpoints. No business logic here: see services."""

from __future__ import annotations

import marshmallow as ma
from flask import send_file
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.orders import services
from app.modules.orders.schemas import (
    AttachmentFileSchema,
    AttachmentFormSchema,
    AttachmentSchema,
    AvailabilityQuerySchema,
    AvailabilityResponseSchema,
    CloseShortSchema,
    DispatchReadinessSchema,
    OrderAllocationSchema,
    OrderHistorySchema,
    OrderListQuerySchema,
    OrderPageSchema,
    OrderSchema,
    ReasonSchema,
    RequestCreateSchema,
    RequestListQuerySchema,
    RequestPageSchema,
    RequestSchema,
    RequestUpdateSchema,
    WarehouseOptionSchema,
)

READ_REQUESTS, CREATE = services.READ_REQUESTS, services.CREATE
READ_ORDERS, MANAGE = services.READ_ORDERS, services.MANAGE

requests_blp = Blueprint(
    "requests", __name__, description="Solicitudes de despacho, retiro e ingreso de mercadería."
)
orders_blp = Blueprint(
    "orders", __name__, description="Pedidos generados por solicitudes aprobadas."
)
availability_blp = Blueprint(
    "availability", __name__, description="Disponibilidad para reservar por producto."
)


# --------------------------------------------------------------------------- requests
@requests_blp.route("")
class Requests(MethodView):
    @require_permission(READ_REQUESTS)
    @requests_blp.arguments(RequestListQuerySchema, location="query", unknown=ma.RAISE)
    @requests_blp.response(200, RequestPageSchema)
    def get(self, args):
        """Listar solicitudes"""
        return services.list_requests(current_auth(), args)

    @require_permission(CREATE)
    @requests_blp.arguments(RequestCreateSchema)
    @requests_blp.response(201, RequestSchema)
    def post(self, data):
        """Crear solicitud (borrador)"""
        return services.create_request(current_auth(), data)


@requests_blp.route("/warehouse-options")
class RequestWarehouseOptions(MethodView):
    @require_permission()
    @requests_blp.response(200, WarehouseOptionSchema(many=True))
    @requests_blp.doc(description="Permisos requeridos: `orders.create` o `requests.read`.")
    def get(self):
        """Depósitos activos para solicitudes"""
        return services.warehouse_options(current_auth())


@requests_blp.route("/<uuid:request_id>")
class RequestById(MethodView):
    @require_permission(READ_REQUESTS)
    @requests_blp.response(200, RequestSchema)
    def get(self, request_id):
        """Detalle de solicitud"""
        return services.get_request(current_auth(), request_id)

    @require_permission(CREATE)
    @requests_blp.arguments(RequestUpdateSchema)
    @requests_blp.response(200, RequestSchema)
    def patch(self, data, request_id):
        """Modificar solicitud (solo borrador; incrementa la versión)"""
        return services.update_request(current_auth(), request_id, data)


@requests_blp.route("/<uuid:request_id>/submit")
class RequestSubmit(MethodView):
    @require_permission(CREATE)
    @requests_blp.response(200, RequestSchema)
    def post(self, request_id):
        """Enviar a aprobación (congela la política; sin aprobación requerida se convierte)"""
        return services.submit_request(current_auth(), request_id)


@requests_blp.route("/<uuid:request_id>/withdraw")
class RequestWithdraw(MethodView):
    @require_permission(CREATE)
    @requests_blp.arguments(ReasonSchema)
    @requests_blp.response(200, RequestSchema)
    def post(self, data, request_id):
        """Retirar (vuelve a borrador; las aprobaciones de la versión dejan de contar)"""
        return services.withdraw_request(current_auth(), request_id, data)


@requests_blp.route("/<uuid:request_id>/cancel")
class RequestCancel(MethodView):
    @require_permission(CREATE)
    @requests_blp.arguments(ReasonSchema)
    @requests_blp.response(200, RequestSchema)
    def post(self, data, request_id):
        """Cancelar (borrador o enviada)"""
        return services.cancel_request(current_auth(), request_id, data)


@requests_blp.route("/<uuid:request_id>/attachments")
class RequestAttachments(MethodView):
    @require_permission(CREATE)
    @requests_blp.arguments(AttachmentFormSchema, location="form")
    @requests_blp.arguments(AttachmentFileSchema, location="files")
    @requests_blp.response(201, AttachmentSchema)
    def post(self, form, files, request_id):
        """Adjuntar archivo (PDF, JPEG, PNG o WEBP; máximo 10 MB)"""
        return services.upload_attachment(
            current_auth(), request_id, files.get("file"), form.get("description")
        )


@requests_blp.route("/<uuid:request_id>/attachments/<uuid:attachment_id>/download")
class RequestAttachmentDownload(MethodView):
    @require_permission(READ_REQUESTS)
    @requests_blp.doc(
        responses={
            "200": {
                "description": "Archivo (Content-Disposition: attachment)",
                "content": {"application/octet-stream": {}},
            }
        }
    )
    def get(self, request_id, attachment_id):
        """Descargar adjunto"""
        attachment = services.attachment_file(current_auth(), request_id, attachment_id)
        response = send_file(
            attachment.path,
            mimetype=attachment.content_type,
            as_attachment=True,
            download_name=attachment.file_name,
            conditional=False,
            etag=False,
            max_age=0,
        )
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response


# --------------------------------------------------------------------------- availability
@availability_blp.route("")
class Availability(MethodView):
    @require_permission(READ_ORDERS)
    @availability_blp.arguments(AvailabilityQuerySchema, location="query", unknown=ma.RAISE)
    @availability_blp.response(200, AvailabilityResponseSchema)
    def get(self, args):
        """Disponible para reservar por producto (y lote)"""
        return services.availability(current_auth(), args)


# --------------------------------------------------------------------------- orders
@orders_blp.route("")
class Orders(MethodView):
    @require_permission(READ_ORDERS)
    @orders_blp.arguments(OrderListQuerySchema, location="query", unknown=ma.RAISE)
    @orders_blp.response(200, OrderPageSchema)
    def get(self, args):
        """Listar pedidos"""
        return services.list_orders(current_auth(), args)


@orders_blp.route("/<uuid:order_id>")
class OrderById(MethodView):
    @require_permission(READ_ORDERS)
    @orders_blp.response(200, OrderSchema)
    def get(self, order_id):
        """Detalle de pedido"""
        return services.get_order(current_auth(), order_id)


@orders_blp.route("/<uuid:order_id>/history")
class OrderHistory(MethodView):
    @require_permission(READ_ORDERS)
    @orders_blp.response(200, OrderHistorySchema)
    def get(self, order_id):
        """Historial del pedido"""
        return services.order_history(current_auth(), order_id)


@orders_blp.route("/<uuid:order_id>/dispatch-readiness")
class OrderDispatchReadiness(MethodView):
    @require_permission(READ_ORDERS, internal_only=True)
    @orders_blp.response(200, DispatchReadinessSchema)
    def get(self, order_id):
        """Controles previos al despacho (solo internos)"""
        return services.dispatch_readiness(current_auth(), order_id)


@orders_blp.route("/<uuid:order_id>/allocate")
class OrderAllocate(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @orders_blp.response(200, OrderAllocationSchema)
    def post(self, order_id):
        """Reservar lo pendiente sin reservar (amplía la reserva de cada línea)"""
        return services.allocate_order(current_auth(), order_id)


@orders_blp.route("/<uuid:order_id>/close-short")
class OrderCloseShort(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @orders_blp.arguments(CloseShortSchema)
    @orders_blp.response(200, OrderSchema)
    def post(self, data, order_id):
        """Cerrar como faltante lo pendiente sin reservar"""
        return services.close_short(current_auth(), order_id, data)


@orders_blp.route("/<uuid:order_id>/cancel")
class OrderCancel(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @orders_blp.arguments(ReasonSchema)
    @orders_blp.response(200, OrderSchema)
    def post(self, data, order_id):
        """Cancelar pedido (libera las reservas de lo no preparado)"""
        return services.cancel_order(current_auth(), order_id, data)
