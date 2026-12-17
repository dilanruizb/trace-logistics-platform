"""Delivery endpoints: ``/shipments/{id}/delivery*``, ``/shipments/{id}/reschedule`` and
``/delivery-attempts``. No business logic here: see services."""

from __future__ import annotations

from flask import request, send_file
from flask.views import MethodView
from flask_smorest import Blueprint

from app.core.config import EVIDENCE_MAX_UPLOAD_BYTES
from app.core.permissions import current_auth, require_permission
from app.modules.deliveries import services
from app.modules.deliveries.schemas import (
    MAX_EVIDENCES_PER_ATTEMPT,
    DeliveryAttemptSchema,
    DeliveryAttemptsSchema,
    DeliveryEvidenceFileSchema,
    DeliveryEvidenceFormSchema,
    DeliveryEvidenceSchema,
    DeliveryEvidenceVoidSchema,
    DeliverySchema,
    RescheduleSchema,
)

READ, RECORD, MANAGE = services.READ, services.RECORD, services.MANAGE

shipment_deliveries_blp = Blueprint(
    "shipment_deliveries", __name__, description="Entregas de un envío: intentos y reprogramación."
)
delivery_attempts_blp = Blueprint(
    "delivery_attempts", __name__, description="Intentos de entrega y sus evidencias."
)

IDEMPOTENCY_HEADER_DOC = {
    "name": services.IDEMPOTENCY_KEY_HEADER,
    "in": "header",
    "required": True,
    "description": "Clave única por intento (^[A-Za-z0-9_-]{8,64}$). Repetirla sobre el mismo "
    "envío devuelve el intento original (200, Idempotent-Replay: true); con otro envío: 409.",
    "schema": {"type": "string", "pattern": "^[A-Za-z0-9_-]{8,64}$"},
}
ATTEMPT_REQUEST_BODY = {
    "required": True,
    "content": {
        "multipart/form-data": {
            "schema": {
                "type": "object",
                "required": ["data"],
                "properties": {
                    "data": {
                        "type": "string",
                        "description": "JSON del intento: result*, attempted_at, receiver_name, "
                        "receiver_document, receiver_relationship, failure_reason, notes, "
                        "declared_latitude, declared_longitude, declared_location_text, "
                        "items[{shipment_item_id, delivered_quantity}], "
                        "evidences[{field, evidence_type, description, captured_at, "
                        "declared_latitude, declared_longitude}].",
                    },
                    "file0": {"type": "string", "format": "binary"},
                    "file1": {"type": "string", "format": "binary"},
                },
            }
        }
    },
}
# The 10 MB file limit applies to each file: the whole request may carry several.
ATTEMPT_MAX_REQUEST_BYTES = EVIDENCE_MAX_UPLOAD_BYTES * MAX_EVIDENCES_PER_ATTEMPT + 1024 * 1024


# --------------------------------------------------------------------------- shipment
@shipment_deliveries_blp.route("/<uuid:shipment_id>/delivery")
class ShipmentDelivery(MethodView):
    @require_permission(READ)
    @shipment_deliveries_blp.response(200, DeliverySchema)
    def get(self, shipment_id):
        """Estado de entrega del envío: ítems, intentos y acciones disponibles"""
        return services.get_delivery(current_auth(), shipment_id)


@shipment_deliveries_blp.route("/<uuid:shipment_id>/delivery-attempts")
class ShipmentDeliveryAttempts(MethodView):
    @require_permission(READ)
    @shipment_deliveries_blp.response(200, DeliveryAttemptsSchema)
    def get(self, shipment_id):
        """Intentos de entrega del envío (orden cronológico)"""
        return services.list_attempts(current_auth(), shipment_id)

    @require_permission()
    @shipment_deliveries_blp.response(201, DeliveryAttemptSchema)
    @shipment_deliveries_blp.alt_response(
        200, schema=DeliveryAttemptSchema, description="Reintento idempotente: intento original"
    )
    @shipment_deliveries_blp.doc(
        parameters=[IDEMPOTENCY_HEADER_DOC],
        requestBody=ATTEMPT_REQUEST_BODY,
        description=(
            "Permisos: `deliveries.record` (internos y usuarios transportista de sus envíos). "
            "multipart/form-data: `data` (JSON) y archivos `file0`, `file1`, … (JPEG, PNG, WEBP; "
            "PDF solo como DOCUMENT; máx. 10 MB c/u)."
        ),
    )
    def post(self, shipment_id):
        """Registrar un intento de entrega (completa, parcial o fallida) con sus evidencias"""
        # Several evidences travel in one request (checked after the authentication).
        request.max_content_length = ATTEMPT_MAX_REQUEST_BYTES
        attempt, replayed = services.record_attempt(
            current_auth(),
            shipment_id,
            request.form.get("data"),
            request.files,
            request.headers.get(services.IDEMPOTENCY_KEY_HEADER),
        )
        if replayed:
            return attempt, 200, {"Idempotent-Replay": "true"}
        return attempt


@shipment_deliveries_blp.route("/<uuid:shipment_id>/reschedule")
class ShipmentReschedule(MethodView):
    @require_permission()
    @shipment_deliveries_blp.arguments(RescheduleSchema)
    @shipment_deliveries_blp.response(200, DeliverySchema)
    @shipment_deliveries_blp.doc(description="Permisos: `deliveries.record`.")
    def post(self, data, shipment_id):
        """Reprogramar una entrega fallida o parcial (FAILED_DELIVERY -> OUT_FOR_DELIVERY)"""
        return services.reschedule(current_auth(), shipment_id, data)


# --------------------------------------------------------------------------- attempts
@delivery_attempts_blp.route("/<uuid:attempt_id>")
class DeliveryAttemptById(MethodView):
    @require_permission(READ)
    @delivery_attempts_blp.response(200, DeliveryAttemptSchema)
    def get(self, attempt_id):
        """Detalle de un intento de entrega"""
        return services.get_attempt(current_auth(), attempt_id)


@delivery_attempts_blp.route("/<uuid:attempt_id>/evidences")
class DeliveryAttemptEvidences(MethodView):
    @require_permission()
    @delivery_attempts_blp.arguments(DeliveryEvidenceFormSchema, location="form")
    @delivery_attempts_blp.arguments(DeliveryEvidenceFileSchema, location="files")
    @delivery_attempts_blp.response(201, DeliveryEvidenceSchema)
    @delivery_attempts_blp.doc(description="Permisos: `deliveries.record`.")
    def post(self, form, files, attempt_id):
        """Agregar una evidencia a un intento (JPEG, PNG o WEBP; PDF solo como DOCUMENT; 10 MB)"""
        return services.add_evidence(current_auth(), attempt_id, form, files.get("file"))


@delivery_attempts_blp.route("/<uuid:attempt_id>/evidences/<uuid:evidence_id>/download")
class DeliveryEvidenceDownload(MethodView):
    @require_permission(READ)
    @delivery_attempts_blp.doc(
        responses={
            "200": {
                "description": "Archivo (Content-Disposition: attachment)",
                "content": {"application/octet-stream": {}},
            }
        }
    )
    def get(self, attempt_id, evidence_id):
        """Descargar el archivo de una evidencia (anuladas: solo internos con deliveries.manage)"""
        evidence = services.evidence_file(current_auth(), attempt_id, evidence_id)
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
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response


@delivery_attempts_blp.route("/<uuid:attempt_id>/evidences/<uuid:evidence_id>/void")
class DeliveryEvidenceVoid(MethodView):
    @require_permission()
    @delivery_attempts_blp.arguments(DeliveryEvidenceVoidSchema)
    @delivery_attempts_blp.response(200, DeliveryEvidenceSchema)
    @delivery_attempts_blp.doc(description="Permisos: `deliveries.manage` (solo internos).")
    def post(self, data, attempt_id, evidence_id):
        """Anular una evidencia (el archivo y su hash permanecen)"""
        return services.void_evidence(current_auth(), attempt_id, evidence_id, data)
