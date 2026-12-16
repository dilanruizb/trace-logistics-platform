"""Receipt order (/api/v1/receipt-orders), receipt (/api/v1/receipts) and discrepancy
(/api/v1/discrepancies) endpoints. No business logic here: see services."""

from __future__ import annotations

import marshmallow as ma
from flask import request, send_file
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.permissions import current_auth, require_permission
from app.modules.receipts import services
from app.modules.receipts.schemas import (
    DiscrepancyListQuerySchema,
    DiscrepancyPageSchema,
    DiscrepancyResolveSchema,
    DiscrepancySchema,
    EvidenceFileSchema,
    EvidenceFormSchema,
    EvidenceSchema,
    ReceiptCreateSchema,
    ReceiptListQuerySchema,
    ReceiptOrderCloseSchema,
    ReceiptOrderCreateSchema,
    ReceiptOrderListQuerySchema,
    ReceiptOrderPageSchema,
    ReceiptOrderSchema,
    ReceiptOrderUpdateSchema,
    ReceiptPageSchema,
    ReceiptSchema,
)

READ, CREATE, RESOLVE = services.READ, services.CREATE, services.RESOLVE

receipt_orders_blp = Blueprint(
    "receipt_orders", __name__, description="Órdenes de recepción (mercadería esperada)."
)
receipts_blp = Blueprint(
    "receipts", __name__, description="Recepciones confirmadas y sus evidencias."
)
discrepancies_blp = Blueprint("discrepancies", __name__, description="Discrepancias de recepción.")


# --------------------------------------------------------------------------- receipt orders
@receipt_orders_blp.route("")
class ReceiptOrders(MethodView):
    @require_permission(READ)
    @receipt_orders_blp.arguments(ReceiptOrderListQuerySchema, location="query", unknown=ma.RAISE)
    @receipt_orders_blp.response(200, ReceiptOrderPageSchema)
    def get(self, args):
        """Listar órdenes de recepción"""
        return services.list_receipt_orders(current_auth(), args)

    @require_permission(CREATE)
    @receipt_orders_blp.arguments(ReceiptOrderCreateSchema)
    @receipt_orders_blp.response(201, ReceiptOrderSchema)
    def post(self, data):
        """Crear orden de recepción"""
        return services.create_receipt_order(current_auth(), data)


@receipt_orders_blp.route("/<uuid:order_id>")
class ReceiptOrderById(MethodView):
    @require_permission(READ)
    @receipt_orders_blp.response(200, ReceiptOrderSchema)
    def get(self, order_id):
        """Detalle de orden de recepción"""
        return services.get_receipt_order(current_auth(), order_id)

    @require_permission(CREATE)
    @receipt_orders_blp.arguments(ReceiptOrderUpdateSchema)
    @receipt_orders_blp.response(200, ReceiptOrderSchema)
    def patch(self, data, order_id):
        """Modificar cabecera (solo OPEN sin recepciones)"""
        return services.update_receipt_order(current_auth(), order_id, data)


@receipt_orders_blp.route("/<uuid:order_id>/cancel")
class ReceiptOrderCancel(MethodView):
    @require_permission(CREATE)
    @receipt_orders_blp.response(200, ReceiptOrderSchema)
    def post(self, order_id):
        """Cancelar (sin recepciones)"""
        return services.cancel_receipt_order(current_auth(), order_id)


@receipt_orders_blp.route("/<uuid:order_id>/close")
class ReceiptOrderClose(MethodView):
    @require_permission(CREATE)
    @receipt_orders_blp.arguments(ReceiptOrderCloseSchema)
    @receipt_orders_blp.response(200, ReceiptOrderSchema)
    def post(self, data, order_id):
        """Cerrar con faltantes (registra discrepancias SHORTAGE)"""
        return services.close_receipt_order(current_auth(), order_id, data)


IDEMPOTENCY_HEADER_DOC = {
    "name": services.IDEMPOTENCY_KEY_HEADER,
    "in": "header",
    "required": True,
    "description": "Clave única por recepción (^[A-Za-z0-9_-]{8,64}$). Reintentar con la misma "
    "clave y el mismo cuerpo devuelve la recepción original (200, Idempotent-Replayed: true).",
    "schema": {"type": "string", "pattern": "^[A-Za-z0-9_-]{8,64}$"},
}


@receipt_orders_blp.route("/<uuid:order_id>/receipts")
class ReceiptOrderReceipts(MethodView):
    @require_permission(CREATE)
    @receipt_orders_blp.arguments(ReceiptCreateSchema)
    @receipt_orders_blp.response(201, ReceiptSchema)
    @receipt_orders_blp.alt_response(
        200, schema=ReceiptSchema, description="Reintento idempotente: recepción original"
    )
    @receipt_orders_blp.doc(parameters=[IDEMPOTENCY_HEADER_DOC])
    def post(self, data, order_id):
        """Registrar una recepción (confirma la mercadería: movimientos RECEIPT)"""
        receipt, replayed = services.register_receipt(
            current_auth(), order_id, data, request.headers.get(services.IDEMPOTENCY_KEY_HEADER)
        )
        if replayed:
            return receipt, 200, {"Idempotent-Replayed": "true"}
        return receipt


# --------------------------------------------------------------------------- receipts
@receipts_blp.route("")
class Receipts(MethodView):
    @require_permission(READ)
    @receipts_blp.arguments(ReceiptListQuerySchema, location="query", unknown=ma.RAISE)
    @receipts_blp.response(200, ReceiptPageSchema)
    def get(self, args):
        """Listar recepciones"""
        return services.list_receipts(current_auth(), args)


@receipts_blp.route("/<uuid:receipt_id>")
class ReceiptById(MethodView):
    @require_permission(READ)
    @receipts_blp.response(200, ReceiptSchema)
    def get(self, receipt_id):
        """Detalle de recepción"""
        return services.get_receipt(current_auth(), receipt_id)


@receipts_blp.route("/<uuid:receipt_id>/evidences")
class ReceiptEvidences(MethodView):
    @require_permission(CREATE)
    @receipts_blp.arguments(EvidenceFormSchema, location="form")
    @receipts_blp.arguments(EvidenceFileSchema, location="files")
    @receipts_blp.response(201, EvidenceSchema)
    def post(self, form, files, receipt_id):
        """Adjuntar evidencia (JPEG, PNG, WEBP o PDF; máximo 10 MB)"""
        return services.upload_evidence(
            current_auth(), receipt_id, files.get("file"), form.get("description")
        )


@receipts_blp.route("/<uuid:receipt_id>/evidences/<uuid:evidence_id>/download")
class ReceiptEvidenceDownload(MethodView):
    @require_permission(READ)
    @receipts_blp.doc(
        responses={
            "200": {
                "description": "Archivo (Content-Disposition: attachment)",
                "content": {"application/octet-stream": {}},
            }
        }
    )
    def get(self, receipt_id, evidence_id):
        """Descargar evidencia"""
        evidence = services.evidence_file(current_auth(), receipt_id, evidence_id)
        response = send_file(
            evidence.path,
            mimetype=evidence.content_type,
            as_attachment=True,
            download_name=evidence.file_name,
            conditional=False,
            etag=False,
            max_age=0,
        )
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response


# --------------------------------------------------------------------------- discrepancies
@discrepancies_blp.route("")
class Discrepancies(MethodView):
    @require_permission(READ)
    @discrepancies_blp.arguments(DiscrepancyListQuerySchema, location="query", unknown=ma.RAISE)
    @discrepancies_blp.response(200, DiscrepancyPageSchema)
    def get(self, args):
        """Listar discrepancias"""
        return services.list_discrepancies(current_auth(), args)


@discrepancies_blp.route("/<uuid:discrepancy_id>/resolve")
class DiscrepancyResolve(MethodView):
    @require_permission(RESOLVE)
    @discrepancies_blp.arguments(DiscrepancyResolveSchema)
    @discrepancies_blp.response(200, DiscrepancySchema)
    def post(self, data, discrepancy_id):
        """Resolver discrepancia"""
        return services.resolve_discrepancy(current_auth(), discrepancy_id, data)
