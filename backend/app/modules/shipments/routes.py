"""Shipment (/api/v1/shipments), order shipment (POST /api/v1/orders/{id}/shipments), dispatch
(/api/v1/dispatches) and carrier webhook (/api/v1/integrations/carriers) endpoints. No business
logic here: see services."""

from __future__ import annotations

import marshmallow as ma
from flask import request, send_file
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.shipments import services
from app.modules.shipments.schemas import (
    DispatchConfirmSchema,
    DispatchCreateSchema,
    DispatchListQuerySchema,
    DispatchPageSchema,
    DispatchSchema,
    DispatchShipmentsSchema,
    DocumentFileSchema,
    DocumentFormSchema,
    DocumentSchema,
    ManifestSchema,
    PackageCreateSchema,
    PackageSchema,
    PackageUpdateSchema,
    ShipmentCreateSchema,
    ShipmentListQuerySchema,
    ShipmentPageSchema,
    ShipmentReasonSchema,
    ShipmentReturnSchema,
    ShipmentSchema,
    ShipmentUpdateSchema,
    TrackingEventCreateSchema,
    TrackingEventSchema,
    TrackingSchema,
    WebhookResultSchema,
)

READ, MANAGE, TRACK = services.READ, services.MANAGE, services.TRACK

order_shipments_blp = Blueprint(
    "order_shipments", __name__, description="Alta de envíos de un pedido."
)
shipments_blp = Blueprint(
    "shipments", __name__, description="Envíos, paquetes, seguimiento y devoluciones."
)
dispatches_blp = Blueprint("dispatches", __name__, description="Despachos (salida del depósito).")
integrations_blp = Blueprint(
    "carrier_integrations", __name__, description="Integración de seguimiento de transportistas."
)


# --------------------------------------------------------------------------- order -> shipments
@order_shipments_blp.route("/<uuid:order_id>/shipments")
class OrderShipments(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @order_shipments_blp.arguments(ShipmentCreateSchema)
    @order_shipments_blp.response(201, ShipmentSchema)
    def post(self, data, order_id):
        """Crear un envío del pedido (pendiente de despacho)"""
        return services.create_shipment(current_auth(), order_id, data)


# --------------------------------------------------------------------------- shipments
@shipments_blp.route("")
class Shipments(MethodView):
    @require_permission(READ)
    @shipments_blp.arguments(ShipmentListQuerySchema, location="query", unknown=ma.RAISE)
    @shipments_blp.response(200, ShipmentPageSchema)
    def get(self, args):
        """Listar envíos (clientes: los suyos; transportistas: los asignados y despachados)"""
        return services.list_shipments(current_auth(), args)


@shipments_blp.route("/by-tracking/<string:tracking_code>")
class ShipmentByTracking(MethodView):
    @require_permission(READ)
    @shipments_blp.response(200, ShipmentSchema)
    def get(self, tracking_code):
        """Buscar un envío por su código de seguimiento"""
        return services.get_by_tracking(current_auth(), tracking_code)


@shipments_blp.route("/<uuid:shipment_id>")
class ShipmentById(MethodView):
    @require_permission(READ)
    @shipments_blp.response(200, ShipmentSchema)
    def get(self, shipment_id):
        """Detalle de envío"""
        return services.get_shipment(current_auth(), shipment_id)

    @require_permission()
    @shipments_blp.arguments(ShipmentUpdateSchema)
    @shipments_blp.response(200, ShipmentSchema)
    @shipments_blp.doc(
        description=(
            "Permisos: `shipments.manage` (pendiente: transportista, servicio, destino y notas; "
            "la referencia externa también después) o, para usuarios transportistas sobre sus "
            "envíos, `shipments.track` (solo `external_reference`)."
        )
    )
    def patch(self, data, shipment_id):
        """Modificar un envío"""
        return services.update_shipment(current_auth(), shipment_id, data)


@shipments_blp.route("/<uuid:shipment_id>/mark-ready")
class ShipmentMarkReady(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @shipments_blp.response(200, ShipmentSchema)
    def post(self, shipment_id):
        """Marcar el envío como preparado (PENDING -> READY)"""
        return services.mark_ready(current_auth(), shipment_id)


@shipments_blp.route("/<uuid:shipment_id>/reopen")
class ShipmentReopen(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @shipments_blp.response(200, ShipmentSchema)
    def post(self, shipment_id):
        """Reabrir un envío preparado (READY -> PENDING)"""
        return services.reopen_shipment(current_auth(), shipment_id)


@shipments_blp.route("/<uuid:shipment_id>/cancel")
class ShipmentCancel(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @shipments_blp.arguments(ShipmentReasonSchema)
    @shipments_blp.response(200, ShipmentSchema)
    def post(self, data, shipment_id):
        """Cancelar un envío pendiente o preparado"""
        return services.cancel_shipment(current_auth(), shipment_id, data)


@shipments_blp.route("/<uuid:shipment_id>/return")
class ShipmentReturn(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @shipments_blp.arguments(ShipmentReturnSchema)
    @shipments_blp.response(200, ShipmentSchema)
    def post(self, data, shipment_id):
        """Registrar la devolución (ingresa a una ubicación RETURNS en inspección)"""
        return services.return_shipment(current_auth(), shipment_id, data)


@shipments_blp.route("/<uuid:shipment_id>/packages")
class ShipmentPackages(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @shipments_blp.arguments(PackageCreateSchema)
    @shipments_blp.response(201, PackageSchema)
    def post(self, data, shipment_id):
        """Agregar un paquete (solo con el envío pendiente)"""
        return services.create_package(current_auth(), shipment_id, data)


@shipments_blp.route("/<uuid:shipment_id>/packages/<uuid:package_id>")
class ShipmentPackageById(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @shipments_blp.arguments(PackageUpdateSchema)
    @shipments_blp.response(200, PackageSchema)
    def patch(self, data, shipment_id, package_id):
        """Modificar un paquete (si se envían ítems se reemplazan)"""
        return services.update_package(current_auth(), shipment_id, package_id, data)


@shipments_blp.route("/<uuid:shipment_id>/packages/<uuid:package_id>/remove")
class ShipmentPackageRemove(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @shipments_blp.response(200, ShipmentSchema)
    def post(self, shipment_id, package_id):
        """Quitar un paquete (solo con el envío pendiente)"""
        return services.remove_package(current_auth(), shipment_id, package_id)


@shipments_blp.route("/<uuid:shipment_id>/tracking")
class ShipmentTracking(MethodView):
    @require_permission(READ)
    @shipments_blp.response(200, TrackingSchema)
    def get(self, shipment_id):
        """Historial de seguimiento (orden cronológico)"""
        return services.list_tracking(current_auth(), shipment_id)


@shipments_blp.route("/<uuid:shipment_id>/tracking-events")
class ShipmentTrackingEvents(MethodView):
    @require_permission(TRACK)
    @shipments_blp.arguments(TrackingEventCreateSchema)
    @shipments_blp.response(201, TrackingEventSchema)
    def post(self, data, shipment_id):
        """Registrar un evento de seguimiento (estado o nota)"""
        return services.create_tracking_event(current_auth(), shipment_id, data)


# --------------------------------------------------------------------------- dispatches
@dispatches_blp.route("")
class Dispatches(MethodView):
    @require_permission(READ, internal_only=True)
    @dispatches_blp.arguments(DispatchListQuerySchema, location="query", unknown=ma.RAISE)
    @dispatches_blp.response(200, DispatchPageSchema)
    def get(self, args):
        """Listar despachos"""
        return services.list_dispatches(current_auth(), args)

    @require_permission(MANAGE, internal_only=True)
    @dispatches_blp.arguments(DispatchCreateSchema)
    @dispatches_blp.response(201, DispatchSchema)
    def post(self, data):
        """Crear un despacho abierto (opcionalmente con envíos preparados)"""
        return services.create_dispatch(current_auth(), data)


@dispatches_blp.route("/<uuid:dispatch_id>")
class DispatchById(MethodView):
    @require_permission(READ, internal_only=True)
    @dispatches_blp.response(200, DispatchSchema)
    def get(self, dispatch_id):
        """Detalle de despacho"""
        return services.get_dispatch(current_auth(), dispatch_id)


@dispatches_blp.route("/<uuid:dispatch_id>/shipments")
class DispatchShipments(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @dispatches_blp.arguments(DispatchShipmentsSchema)
    @dispatches_blp.response(200, DispatchSchema)
    def post(self, data, dispatch_id):
        """Agregar envíos preparados al despacho abierto"""
        return services.add_dispatch_shipments(current_auth(), dispatch_id, data)


@dispatches_blp.route("/<uuid:dispatch_id>/shipments/<uuid:shipment_id>/remove")
class DispatchShipmentRemove(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @dispatches_blp.response(200, DispatchSchema)
    def post(self, dispatch_id, shipment_id):
        """Quitar un envío del despacho abierto (queda preparado)"""
        return services.remove_dispatch_shipment(current_auth(), dispatch_id, shipment_id)


@dispatches_blp.route("/<uuid:dispatch_id>/confirm")
class DispatchConfirm(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @dispatches_blp.arguments(DispatchConfirmSchema)
    @dispatches_blp.response(200, DispatchSchema)
    def post(self, data, dispatch_id):
        """Confirmar el despacho: egreso de inventario y envíos DISPATCHED (atómico)"""
        return services.confirm_dispatch(current_auth(), dispatch_id, data)


@dispatches_blp.route("/<uuid:dispatch_id>/cancel")
class DispatchCancel(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @dispatches_blp.arguments(ShipmentReasonSchema)
    @dispatches_blp.response(200, DispatchSchema)
    def post(self, data, dispatch_id):
        """Cancelar un despacho abierto (los envíos quedan preparados)"""
        return services.cancel_dispatch(current_auth(), dispatch_id, data)


@dispatches_blp.route("/<uuid:dispatch_id>/documents")
class DispatchDocuments(MethodView):
    @require_permission(MANAGE, internal_only=True)
    @dispatches_blp.arguments(DocumentFormSchema, location="form")
    @dispatches_blp.arguments(DocumentFileSchema, location="files")
    @dispatches_blp.response(201, DocumentSchema)
    def post(self, form, files, dispatch_id):
        """Adjuntar un documento (PDF, JPEG, PNG o WEBP; máximo 10 MB)"""
        return services.upload_document(current_auth(), dispatch_id, files.get("file"), form)


@dispatches_blp.route("/<uuid:dispatch_id>/documents/<uuid:document_id>/download")
class DispatchDocumentDownload(MethodView):
    @require_permission(READ, internal_only=True)
    @dispatches_blp.doc(
        responses={
            "200": {
                "description": "Archivo (Content-Disposition: attachment)",
                "content": {"application/octet-stream": {}},
            }
        }
    )
    def get(self, dispatch_id, document_id):
        """Descargar un documento del despacho"""
        document = services.document_file(current_auth(), dispatch_id, document_id)
        response = send_file(
            document.path,
            mimetype=document.content_type,
            as_attachment=True,
            download_name=document.file_name,
            conditional=False,
            etag=False,
            max_age=0,
        )
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response


@dispatches_blp.route("/<uuid:dispatch_id>/manifest")
class DispatchManifest(MethodView):
    @require_permission(READ, internal_only=True)
    @dispatches_blp.response(200, ManifestSchema)
    def get(self, dispatch_id):
        """Datos para imprimir el manifiesto del despacho"""
        return services.dispatch_manifest(current_auth(), dispatch_id)


# --------------------------------------------------------------------------- carrier webhook
@integrations_blp.route("/carriers/<string:carrier_code>/tracking")
class CarrierTrackingWebhook(MethodView):
    @integrations_blp.response(200, WebhookResultSchema)
    @integrations_blp.doc(
        security=[],
        parameters=[
            {
                "in": "header",
                "name": "X-Trace-Signature",
                "required": True,
                "schema": {"type": "string"},
                "description": "`sha256=<HMAC-SHA256 (hex) del cuerpo; secreto del transportista>`",
            }
        ],
        requestBody={
            "required": True,
            "content": {
                "application/json": {
                    "schema": {"type": "object", "description": "Formato generic_json."}
                }
            },
        },
        description=(
            "Sin JWT: se autentica con la firma HMAC. 404 si el transportista no es de tipo API "
            "o no tiene secreto configurado (CARRIER_WEBHOOK_SECRETS); 401 `invalid_signature`; "
            "idempotente por `event_id`."
        ),
    )
    def post(self, carrier_code):
        """Recibir novedades de seguimiento de un transportista (webhook firmado)"""
        return services.process_carrier_webhook(
            carrier_code, request.get_data(cache=False), request.headers.get("X-Trace-Signature")
        )
