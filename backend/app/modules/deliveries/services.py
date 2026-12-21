"""Delivery attempts, evidences and reschedules (Etapa 7).

Model
- A delivery attempt (INT) is what the carrier (or an internal operator) declares about ONE visit
  to the destination of an ``OUT_FOR_DELIVERY`` shipment: delivered (all pending), partial (part of
  the pending quantity) or failed. Attempts are immutable; so are their items and the reschedules.
  Evidences (signature / photo / document) are never deleted: they are voided with who / when /
  why and the file and its hash remain.
- Quantities live in ``shipment_items`` (``delivered_quantity`` / ``returned_quantity``);
  pending = quantity - delivered - returned. A partial or failed attempt leaves the shipment in
  ``FAILED_DELIVERY`` (with pending quantity); ``DELIVERED`` only when nothing is pending. The rest
  is rescheduled (back to ``OUT_FOR_DELIVERY``, up to ``DELIVERY_MAX_ATTEMPTS`` failed / partial
  attempts) or returned (``shipments.return_shipment``, only what is pending).
- Locations are always what the user declared (``DECLARED``), never verified.

Concurrency: every write is ONE transaction. Lock order: order (+ lines, reservations) ->
shipment -> shipment items. Stock is not touched here. ``attempt_number`` = previous + 1 with the
shipment locked. Files are written before the commit and removed when the transaction fails.

Idempotency: ``POST .../delivery-attempts`` needs an ``Idempotency-Key``: the same key on the same
shipment returns the original attempt (200 + ``Idempotent-Replay: true``); on another shipment of
the customer -> 409 ``idempotency_conflict``.

Isolation: reads are filtered by ``customer_id`` through the shipment (404 outside the scope).
Customers only read (no notes, no recorder); carrier users only their carrier's shipments.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import marshmallow as ma
import sqlalchemy as sa
from flask import current_app
from sqlalchemy.exc import IntegrityError

from app.core import uploads
from app.core.errors import (
    AppError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
    field_error,
    register_constraint_error,
)
from app.core.events import EventStore
from app.core.permissions import AuthContext
from app.core.tenancy import INTERNAL_USER_REQUIRED, scope_violation
from app.extensions import db
from app.modules.deliveries.models import (
    ATTEMPT_FUTURE_TOLERANCE_SECONDS,
    DeliveryAttempt,
    DeliveryAttemptItem,
    DeliveryEvidence,
    DeliveryReschedule,
)
from app.modules.deliveries.schemas import (
    AttemptDataSchema,
    DeliveryEvidenceFormSchema,
)
from app.modules.notifications.emit import emit
from app.modules.orders import services as orders
from app.modules.shipments import services as shipments
from app.modules.shipments.models import SHIPMENT_DISPATCHED_STATUSES, Shipment, ShipmentItem

READ = "deliveries.read"
RECORD = "deliveries.record"
MANAGE = "deliveries.manage"

EVIDENCE_AREA = "deliveries"
SHIPMENT_NOT_FOUND = "El envío no existe."
ATTEMPT_NOT_FOUND = "El intento de entrega no existe."
EVIDENCE_NOT_FOUND = "La evidencia no existe."
INTERNAL_ONLY_DELIVERIES = "Solo los usuarios internos y de transportista registran entregas."
INTERNAL_ONLY_MANAGE = "Solo los usuarios internos administran evidencias de entrega."

IDEMPOTENCY_KEY_HEADER = "Idempotency-Key"
IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
IDEMPOTENCY_UNIQUE = "uq_delivery_attempts_customer_idempotency"
IDEMPOTENCY_CONFLICT = "La clave de idempotencia ya se usó con otro envío."
INVALID_IDEMPOTENCY_KEY = (
    "El encabezado Idempotency-Key no es válido: de 8 a 64 caracteres A-Z, a-z, 0-9, '_' o '-'."
)
CLOCK_TOLERANCE = timedelta(seconds=ATTEMPT_FUTURE_TOLERANCE_SECONDS)
PROOF_TYPES = ("SIGNATURE", "PHOTO")
IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp")
# The reschedule date is the operator's local date: one day of tolerance against the UTC date
# (same as ``trg_delivery_reschedules_integrity``).
RESCHEDULE_TOLERANCE_DAYS = 1

EVENT_ATTEMPT_RECORDED = "delivery_attempt_recorded"
EVENT_EVIDENCE_ADDED = "delivery_evidence_added"
EVENT_EVIDENCE_VOIDED = "delivery_evidence_voided"
EVENT_RESCHEDULED = "delivery_rescheduled"

FAILURE_LABELS = {
    "ABSENT": "destinatario ausente",
    "WRONG_ADDRESS": "dirección incorrecta",
    "REFUSED": "entrega rechazada",
    "ADDRESS_INACCESSIBLE": "dirección inaccesible",
    "CLOSED": "domicilio cerrado",
    "OTHER": "otro motivo",
}

_CONCURRENCY = "La operación cambió por otra simultánea. Reintente."
for _constraint, _status, _code, _message in (
    (
        "trg_delivery_attempts_shipment_state",
        409,
        "shipment_not_deliverable",
        "El envío no admite intentos de entrega.",
    ),
    (
        "trg_delivery_attempts_future",
        422,
        "future_date_not_allowed",
        "La fecha del intento no puede ser futura.",
    ),
    (
        "trg_delivery_attempts_before_dispatch",
        422,
        "attempt_before_dispatch",
        "El intento no puede ser anterior al despacho.",
    ),
    ("trg_delivery_attempts_sequence", 409, "concurrency_conflict", _CONCURRENCY),
    ("trg_delivery_attempts_carrier", 409, "concurrency_conflict", _CONCURRENCY),
    (
        "trg_delivery_attempt_items_within_quantity",
        409,
        "delivery_exceeds_pending",
        "La cantidad entregada supera lo pendiente.",
    ),
    ("trg_delivery_attempt_items_same_shipment", 409, "concurrency_conflict", _CONCURRENCY),
    (
        "ck_shipment_items_delivery_within_quantity",
        409,
        "delivery_exceeds_pending",
        "La cantidad entregada supera lo pendiente.",
    ),
    ("trg_shipments_delivered_coherent", 409, "concurrency_conflict", _CONCURRENCY),
    ("trg_shipment_items_delivered_locked", 409, "concurrency_conflict", _CONCURRENCY),
    ("trg_shipment_items_delivery_monotonic", 409, "concurrency_conflict", _CONCURRENCY),
    ("trg_order_lines_delivered_monotonic", 409, "concurrency_conflict", _CONCURRENCY),
    ("ck_order_lines_delivered_within_shipped", 409, "concurrency_conflict", _CONCURRENCY),
    (
        "trg_delivery_reschedules_from_attempt",
        409,
        "shipment_not_deliverable",
        "Solo un intento fallido o parcial se reprograma.",
    ),
    (
        "trg_delivery_reschedules_past_date",
        422,
        "past_date_not_allowed",
        "La fecha de reprogramación no puede ser pasada.",
    ),
    (
        "trg_delivery_evidences_last_valid",
        409,
        "evidence_required",
        "Un intento entregado o parcial necesita al menos una firma o foto válida.",
    ),
    (
        "trg_delivery_evidences_already_voided",
        409,
        "evidence_already_voided",
        "La evidencia ya está anulada.",
    ),
    ("trg_delivery_evidences_no_delete", 409, "record_immutable", "Las evidencias no se borran."),
    ("trg_delivery_evidences_immutable", 409, "record_immutable", "La evidencia no se modifica."),
    ("trg_delivery_attempts_immutable", 409, "record_immutable", "Los intentos no se modifican."),
    (
        "trg_delivery_attempt_items_immutable",
        409,
        "record_immutable",
        "Los intentos no se modifican.",
    ),
    (
        "trg_delivery_reschedules_immutable",
        409,
        "record_immutable",
        "Las reprogramaciones no se modifican.",
    ),
):
    register_constraint_error(_constraint, _status, _code, _message)


# =========================================================================== helpers
def _now() -> datetime:
    return datetime.now(UTC)


def _field_error(field_name: str, message: str, code: str = "validation_error") -> ValidationError:
    return ValidationError(message, code=code, details=field_error(field_name, message))


def fmt(value: Decimal | None) -> str:
    return shipments.fmt(value)


def _constraint_name(error: IntegrityError) -> str | None:
    return getattr(getattr(error.orig, "diag", None), "constraint_name", None)


def _masked_view(ctx: AuthContext) -> bool:
    """Customers do not see notes nor the recorder."""
    return not ctx.is_internal and not ctx.is_carrier


@dataclass
class _Events:
    """Audit events to record after the commit (best effort, like shipments)."""

    items: list[tuple[str, uuid.UUID | None, Any, dict[str, Any]]]

    def __init__(self) -> None:
        self.items = []

    def add(
        self, event_type: str, actor: uuid.UUID | None, customer_id: Any, payload: dict[str, Any]
    ) -> None:
        self.items.append((event_type, actor, customer_id, payload))

    def record(self) -> None:
        for event_type, actor, customer_id, payload in self.items:
            EventStore.record(
                event_type, actor_user_id=actor, customer_id=customer_id, payload=payload
            )


# =========================================================================== access
def _can_see(ctx: AuthContext, shipment: Shipment) -> bool:
    if ctx.is_carrier:
        return (
            shipment.carrier_id == ctx.carrier_id
            and shipment.status in SHIPMENT_DISPATCHED_STATUSES
            and (ctx.has(READ) or ctx.has(RECORD))
        )
    codes = (READ, RECORD, MANAGE) if ctx.is_internal else (READ,)
    return any(ctx.can_access(code, shipment.customer_id) for code in codes)


def _visible_shipment(ctx: AuthContext, shipment_id: uuid.UUID) -> Shipment:
    shipment = db.session.get(Shipment, shipment_id)
    if shipment is None or not _can_see(ctx, shipment):
        raise NotFoundError(SHIPMENT_NOT_FOUND)
    return shipment


def _can_record(ctx: AuthContext, shipment: Shipment) -> bool:
    if ctx.is_carrier:
        return ctx.has(RECORD) and shipment.carrier_id == ctx.carrier_id
    return ctx.is_internal and ctx.can_access(RECORD, shipment.customer_id)


def _require_recorder(ctx: AuthContext) -> None:
    """403 ``internal_user_required`` for customers; 403 without ``deliveries.record``."""
    if not ctx.is_internal and not ctx.is_carrier:
        raise ForbiddenError(INTERNAL_ONLY_DELIVERIES, code=INTERNAL_USER_REQUIRED)
    if not ctx.has(RECORD):
        raise ForbiddenError(details={"required_permissions": [RECORD]})


def _record_shipment(ctx: AuthContext, shipment_id: uuid.UUID) -> Shipment:
    """Authorize a write on the shipment: 403 (kind of user / permission), 404 (not visible) and
    403 when the permission does not cover the customer."""
    _require_recorder(ctx)
    shipment = _visible_shipment(ctx, shipment_id)
    if not _can_record(ctx, shipment):
        raise scope_violation()
    return shipment


def _visible_attempt(ctx: AuthContext, attempt_id: uuid.UUID) -> tuple[DeliveryAttempt, Shipment]:
    attempt = db.session.get(DeliveryAttempt, attempt_id)
    if attempt is None:
        raise NotFoundError(ATTEMPT_NOT_FOUND)
    try:
        shipment = _visible_shipment(ctx, attempt.shipment_id)
    except NotFoundError:
        raise NotFoundError(ATTEMPT_NOT_FOUND) from None
    return attempt, shipment


# =========================================================================== views
def _decorate_attempts(
    ctx: AuthContext, attempts: list[DeliveryAttempt], shipment: Shipment
) -> list[DeliveryAttempt]:
    masked = _masked_view(ctx)
    hide_void_reason = not ctx.is_internal
    for attempt in attempts:
        attempt.shipment_number = shipment.number
        attempt.view_masked = masked
        for evidence in attempt.evidences:
            evidence.view_masked = masked
            evidence.view_hide_void_reason = hide_void_reason
    return attempts


def _attempts_of(shipment_id: uuid.UUID) -> list[DeliveryAttempt]:
    return list(
        db.session.scalars(
            sa.select(DeliveryAttempt)
            .where(DeliveryAttempt.shipment_id == shipment_id)
            .order_by(DeliveryAttempt.attempt_number)
        )
    )


def _shipment_items(shipment: Shipment) -> list[ShipmentItem]:
    return [item for package in shipment.packages for item in package.items]


def _pending(item: ShipmentItem) -> Decimal:
    return max(item.quantity - item.delivered_quantity - item.returned_quantity, Decimal(0))


def build_delivery(ctx: AuthContext, shipment: Shipment) -> dict[str, Any]:
    """``GET /shipments/{id}/delivery`` payload."""
    attempts = _decorate_attempts(ctx, _attempts_of(shipment.id), shipment)
    max_attempts = int(current_app.config["DELIVERY_MAX_ATTEMPTS"])
    used = sum(1 for attempt in attempts if attempt.result in ("FAILED", "PARTIAL"))
    items = _shipment_items(shipment)
    pending_total = sum((_pending(item) for item in items), Decimal(0))
    recorder = _can_record(ctx, shipment)
    shipments._delivery_extras([shipment])
    return {
        "shipment": shipment,
        "items": items,
        "attempts_used": used,
        "max_attempts": max_attempts,
        "can_record": recorder and shipment.status == "OUT_FOR_DELIVERY" and pending_total > 0,
        "can_reschedule": (
            recorder
            and shipment.status == "FAILED_DELIVERY"
            and pending_total > 0
            and used < max_attempts
        ),
        "scheduled_for": shipment.scheduled_for_date,
        "attempts": attempts,
    }


def get_delivery(ctx: AuthContext, shipment_id: uuid.UUID) -> dict[str, Any]:
    return build_delivery(ctx, _visible_shipment(ctx, shipment_id))


def _reload_delivery(ctx: AuthContext, shipment_id: uuid.UUID) -> dict[str, Any]:
    db.session.expire_all()
    shipment = db.session.get(Shipment, shipment_id)
    return build_delivery(ctx, shipment)  # type: ignore[arg-type]


def list_attempts(ctx: AuthContext, shipment_id: uuid.UUID) -> dict[str, Any]:
    shipment = _visible_shipment(ctx, shipment_id)
    return {"items": _decorate_attempts(ctx, _attempts_of(shipment.id), shipment)}


def get_attempt(ctx: AuthContext, attempt_id: uuid.UUID) -> DeliveryAttempt:
    attempt, shipment = _visible_attempt(ctx, attempt_id)
    return _decorate_attempts(ctx, [attempt], shipment)[0]


def _reload_attempt(ctx: AuthContext, attempt_id: uuid.UUID) -> DeliveryAttempt:
    db.session.expire_all()
    return get_attempt(ctx, attempt_id)


# =========================================================================== locking
def _lock_shipment(shipment_id: uuid.UUID) -> Shipment:
    shipment = db.session.scalar(
        sa.select(Shipment)
        .where(Shipment.id == shipment_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if shipment is None:
        raise NotFoundError(SHIPMENT_NOT_FOUND)
    db.session.expire(shipment, ["packages"])
    return shipment


def _lock_for_write(shipment: Shipment) -> tuple[Any, Shipment, list[ShipmentItem]]:
    """Order (+ lines, reservations) -> shipment -> items; the access was already checked."""
    order = orders.lock_order(shipment.order_id)
    locked = _lock_shipment(shipment.id)
    return order, locked, shipments.lock_items(shipment.id)


# =========================================================================== idempotency
def validate_idempotency_key(raw: str | None) -> str:
    """428 ``idempotency_key_required`` without the header; 422 ``invalid_idempotency_key``."""
    if raw is None or not raw.strip():
        raise AppError(
            "Falta el encabezado Idempotency-Key: genere una clave única por intento y "
            "reutilícela solo para reintentar el mismo registro.",
            code="idempotency_key_required",
            status_code=428,
            details={"header": IDEMPOTENCY_KEY_HEADER},
        )
    if not IDEMPOTENCY_KEY_RE.fullmatch(raw):
        raise ValidationError(
            INVALID_IDEMPOTENCY_KEY,
            code="invalid_idempotency_key",
            details={"header": IDEMPOTENCY_KEY_HEADER},
        )
    return raw


def _existing_attempt(customer_id: uuid.UUID, key: str) -> DeliveryAttempt | None:
    return db.session.scalar(
        sa.select(DeliveryAttempt).where(
            DeliveryAttempt.customer_id == customer_id, DeliveryAttempt.idempotency_key == key
        )
    )


def _replay_or_conflict(shipment_id: uuid.UUID, existing: DeliveryAttempt) -> uuid.UUID:
    """Id of the original attempt (same key, same shipment) or 409 ``idempotency_conflict``."""
    if existing.shipment_id != shipment_id:
        raise ConflictError(
            IDEMPOTENCY_CONFLICT,
            code="idempotency_conflict",
            details={"header": IDEMPOTENCY_KEY_HEADER},
        )
    return existing.id


# =========================================================================== payload parsing
def _load_data(raw: str | None) -> dict[str, Any]:
    if raw is None or not raw.strip():
        raise _field_error("data", "Falta el campo data (JSON del intento).")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise _field_error("data", "El campo data no es un JSON válido.") from None
    if not isinstance(payload, dict):
        raise _field_error("data", "El campo data debe ser un objeto JSON.")
    try:
        return AttemptDataSchema().load(payload)
    except ma.ValidationError as exc:
        raise ValidationError(details={"errors": {"json": exc.normalized_messages()}}) from None


def _load_form(form: Any) -> dict[str, Any]:
    try:
        return DeliveryEvidenceFormSchema().load(
            form.to_dict() if hasattr(form, "to_dict") else form
        )
    except ma.ValidationError as exc:
        raise ValidationError(details={"errors": {"form": exc.normalized_messages()}}) from None


@dataclass
class _StoredFile:
    upload: uploads.ValidatedUpload
    evidence_type: str
    description: str | None
    captured_at: datetime
    latitude: Decimal | None
    longitude: Decimal | None
    stored_name: str | None = None
    path: Path | None = None


def _validate_evidence_file(
    upload: Any, evidence_type: str, prefix: str
) -> uploads.ValidatedUpload:
    validated = uploads.validate_upload(upload)
    if evidence_type in PROOF_TYPES and validated.content_type not in IMAGE_TYPES:
        raise uploads.unsupported_file("La firma y la foto deben ser imágenes JPEG, PNG o WEBP.")
    return validated


def _check_captured_at(captured_at: datetime | None, prefix: str) -> datetime:
    value = captured_at or _now()
    if value > _now() + CLOCK_TOLERANCE:
        raise _field_error(
            f"{prefix}captured_at",
            "La fecha de captura no puede ser futura.",
            code="future_date_not_allowed",
        )
    return value


def _stage_files(data: dict[str, Any], files: Any) -> list[_StoredFile]:
    """Validate every evidence entry against its uploaded file (nothing is written yet)."""
    entries = data["evidences"]
    available = {name for name in files if re.fullmatch(r"file\d{1,3}", name)}
    if len(files) > len(available):
        raise _field_error("evidences", "Los archivos deben llamarse file0, file1, …")
    referenced = {entry["field"] for entry in entries}
    for index, entry in enumerate(entries):
        if entry["field"] not in available:
            raise _field_error(
                f"evidences.{index}.field", f"Falta el archivo {entry['field']} en el envío."
            )
    extra = sorted(available - referenced)
    if extra:
        raise _field_error("evidences", f"El archivo {extra[0]} no tiene su evidencia en data.")
    staged: list[_StoredFile] = []
    for index, entry in enumerate(entries):
        prefix = f"evidences.{index}."
        validated = _validate_evidence_file(files[entry["field"]], entry["evidence_type"], prefix)
        staged.append(
            _StoredFile(
                validated,
                entry["evidence_type"],
                entry.get("description"),
                _check_captured_at(entry.get("captured_at"), prefix),
                entry.get("declared_latitude"),
                entry.get("declared_longitude"),
            )
        )
    return staged


def _require_proof(result: str, staged: list[_StoredFile]) -> None:
    if result in ("DELIVERED", "PARTIAL") and not any(
        s.evidence_type in PROOF_TYPES for s in staged
    ):
        raise ValidationError(
            "Una entrega necesita al menos una evidencia de firma o foto.",
            code="evidence_required",
            details={
                **field_error("evidences", "Adjunte una firma o una foto como evidencia."),
                "allowed_types": list(PROOF_TYPES),
            },
        )


def _discard(staged: list[_StoredFile]) -> None:
    for item in staged:
        if item.path is not None:
            item.path.unlink(missing_ok=True)
            item.path = None


def _evidence_row(
    ctx: AuthContext, shipment: Shipment, attempt_id: uuid.UUID, staged: _StoredFile
) -> DeliveryEvidence:
    assert staged.stored_name is not None  # noqa: S101 - stored just before
    return DeliveryEvidence(
        id=uuid.uuid4(),
        attempt_id=attempt_id,
        shipment_id=shipment.id,
        customer_id=shipment.customer_id,
        evidence_type=staged.evidence_type,
        file_name=staged.upload.file_name,
        stored_name=staged.stored_name,
        content_type=staged.upload.content_type,
        size_bytes=staged.upload.size,
        sha256=staged.upload.sha256,
        description=staged.description,
        captured_at=staged.captured_at,
        declared_latitude=staged.latitude,
        declared_longitude=staged.longitude,
        uploaded_by_id=ctx.user_id,
    )


def _evidence_payload(evidence: DeliveryEvidence) -> dict[str, Any]:
    return {
        "evidence_id": evidence.id,
        "evidence_type": evidence.evidence_type,
        "file_name": evidence.file_name,
        "content_type": evidence.content_type,
        "size_bytes": evidence.size_bytes,
        "sha256": evidence.sha256,
        "has_declared_location": evidence.declared_latitude is not None,
    }


# =========================================================================== record attempt
def _requested_quantities(
    pending: dict[uuid.UUID, Decimal], requested: list[dict[str, Any]]
) -> dict[uuid.UUID, Decimal]:
    delivered: dict[uuid.UUID, Decimal] = {}
    for index, entry in enumerate(requested):
        item_id = entry["shipment_item_id"]
        if item_id not in pending:
            raise _field_error(f"items.{index}.shipment_item_id", "El ítem no pertenece al envío.")
        if item_id in delivered:
            raise _field_error(
                f"items.{index}.shipment_item_id",
                "El ítem figura más de una vez.",
                code="duplicate_item",
            )
        delivered[item_id] = entry["delivered_quantity"]
    for index, entry in enumerate(requested):
        item_id = entry["shipment_item_id"]
        if entry["delivered_quantity"] > pending[item_id]:
            raise ConflictError(
                "La cantidad entregada supera lo pendiente del ítem.",
                code="delivery_exceeds_pending",
                details={
                    "shipment_item_id": str(item_id),
                    "pending": fmt(pending[item_id]),
                    "requested": fmt(entry["delivered_quantity"]),
                    **field_error(f"items.{index}.delivered_quantity", "Supera lo pendiente."),
                },
            )
    return delivered


def _plan_delivery(
    result: str, data: dict[str, Any], items: list[ShipmentItem]
) -> dict[uuid.UUID, Decimal]:
    """Quantity delivered per shipment item (409 ``delivery_exceeds_pending``, 422 shape errors)."""
    pending = {item.id: _pending(item) for item in items}
    total = sum(pending.values(), Decimal(0))
    if result == "FAILED":
        return {}
    if data.get("items"):
        delivered = _requested_quantities(pending, data["items"])
    elif result == "DELIVERED":
        return {item_id: qty for item_id, qty in pending.items() if qty > 0}
    else:  # pragma: no cover - the schema requires the items of a partial attempt
        raise _field_error("items", "Indique las cantidades entregadas.")
    delivered_total = sum(delivered.values(), Decimal(0))
    if result == "DELIVERED" and delivered_total != total:
        raise _field_error(
            "items",
            "Una entrega completa debe cubrir exactamente lo pendiente "
            f"({fmt(total)}); use «parcial» para entregar menos.",
        )
    if result == "PARTIAL" and not (0 < delivered_total < total):
        raise _field_error(
            "items",
            "Una entrega parcial debe entregar más de 0 y menos de lo pendiente "
            f"({fmt(total)}); use «completa» para entregar todo.",
        )
    return delivered


def _tracking_note(result: str, attempt: DeliveryAttempt, delivered: Decimal) -> str:
    reason = FAILURE_LABELS.get(attempt.failure_reason or "", "")
    if result == "DELIVERED":
        return f"Entrega completa. Recibió: {attempt.receiver_name}."
    if result == "PARTIAL":
        return f"Entrega parcial ({fmt(delivered)} u.). Recibió: {attempt.receiver_name}. {reason}."
    return f"Intento de entrega fallido: {reason}."


class _Replay(Exception):
    def __init__(self, attempt_id: uuid.UUID) -> None:
        super().__init__(str(attempt_id))
        self.attempt_id = attempt_id


def record_attempt(
    ctx: AuthContext,
    shipment_id: uuid.UUID,
    raw_data: str | None,
    files: Any,
    idempotency_key: str | None,
) -> tuple[DeliveryAttempt, bool]:
    """Register an attempt. Returns ``(attempt, replayed)``."""
    _require_recorder(ctx)
    key = validate_idempotency_key(idempotency_key)
    visible = _visible_shipment(ctx, shipment_id)
    if not _can_record(ctx, visible):
        raise scope_violation()
    customer_id = visible.customer_id
    existing = _existing_attempt(customer_id, key)
    if existing is not None:
        return _reload_attempt(ctx, _replay_or_conflict(shipment_id, existing)), True

    data = _load_data(raw_data)
    staged = _stage_files(data, files)
    result = data["result"]
    _require_proof(result, staged)
    try:
        return _record_attempt(ctx, visible, data, staged, key), False
    except _Replay as replay:
        return _reload_attempt(ctx, replay.attempt_id), True
    except IntegrityError as exc:
        db.session.rollback()
        _discard(staged)
        if _constraint_name(exc) != IDEMPOTENCY_UNIQUE:
            raise
        # A concurrent request with the same key won: answer as a replay or a conflict.
        existing = _existing_attempt(customer_id, key)
        if existing is None:  # pragma: no cover - the winner committed
            raise ConflictError(
                "La operación entró en conflicto con otra simultánea. Reintente.",
                code="concurrency_conflict",
            ) from exc
        return _reload_attempt(ctx, _replay_or_conflict(shipment_id, existing)), True


def _record_attempt(
    ctx: AuthContext,
    visible: Shipment,
    data: dict[str, Any],
    staged: list[_StoredFile],
    key: str,
) -> DeliveryAttempt:
    result = data["result"]
    try:
        order, shipment, items = _lock_for_write(visible)
        # A concurrent request with the same key committed while this one waited for the locks.
        replay = _existing_attempt(shipment.customer_id, key)
        if replay is not None:
            replay_id = _replay_or_conflict(shipment.id, replay)
            db.session.rollback()
            raise _Replay(replay_id)
        if shipment.status != "OUT_FOR_DELIVERY":
            raise ConflictError(
                "El envío no está en reparto: no admite intentos de entrega.",
                code="shipment_not_deliverable",
                details={"status": shipment.status},
            )
        if not _can_record(ctx, shipment):
            raise NotFoundError(SHIPMENT_NOT_FOUND)
        attempted_at = data.get("attempted_at") or _now()
        if attempted_at > _now() + CLOCK_TOLERANCE:
            raise _field_error(
                "attempted_at",
                "La fecha del intento no puede ser futura.",
                code="future_date_not_allowed",
            )
        if shipment.dispatched_at is not None and attempted_at < shipment.dispatched_at:
            raise _field_error(
                "attempted_at",
                "El intento no puede ser anterior al despacho.",
                code="attempt_before_dispatch",
            )
        delivered = _plan_delivery(result, data, items)
        by_id = {item.id: item for item in items}
        delivered_total = sum(delivered.values(), Decimal(0))
        pending_before = sum((_pending(item) for item in items), Decimal(0))

        last_number = (
            db.session.scalar(
                sa.select(sa.func.max(DeliveryAttempt.attempt_number)).where(
                    DeliveryAttempt.shipment_id == shipment.id
                )
            )
            or 0
        )
        attempt = DeliveryAttempt(
            id=uuid.uuid4(),
            shipment_id=shipment.id,
            customer_id=shipment.customer_id,
            carrier_id=shipment.carrier_id,
            attempt_number=last_number + 1,
            attempted_at=attempted_at,
            result=result,
            receiver_name=data.get("receiver_name"),
            receiver_document=data.get("receiver_document"),
            receiver_relationship=data.get("receiver_relationship"),
            failure_reason=None if result == "DELIVERED" else data.get("failure_reason"),
            notes=data.get("notes"),
            delivery_address=dict(shipment.destination or {}),
            declared_latitude=data.get("declared_latitude"),
            declared_longitude=data.get("declared_longitude"),
            declared_location_text=data.get("declared_location_text"),
            recorded_by_id=ctx.user_id,
            recorded_by_carrier_user=ctx.is_carrier,
            idempotency_key=key,
        )
        db.session.add(attempt)
        db.session.flush()

        # Quantities first: the items of a DELIVERED shipment are locked by the database.
        lines = {line.id: line for line in orders.order_lines(order)}
        delivered_by_line: dict[uuid.UUID, Decimal] = {}
        for item_id, quantity in delivered.items():
            item = by_id[item_id]
            db.session.add(
                DeliveryAttemptItem(
                    id=uuid.uuid4(),
                    attempt_id=attempt.id,
                    shipment_item_id=item.id,
                    customer_id=shipment.customer_id,
                    delivered_quantity=quantity,
                )
            )
            item.delivered_quantity = item.delivered_quantity + quantity
            delivered_by_line[item.order_line_id] = (
                delivered_by_line.get(item.order_line_id, Decimal(0)) + quantity
            )
        for line_id, quantity in delivered_by_line.items():
            lines[line_id].delivered_quantity = lines[line_id].delivered_quantity + quantity
        db.session.flush()

        previous_status = shipment.status
        shipment.status = (
            "DELIVERED" if pending_before - delivered_total <= 0 else "FAILED_DELIVERY"
        )
        shipment.updated_by_id = ctx.user_id
        db.session.flush()
        shipments._add_tracking_event(
            shipment,
            shipment.status,
            source="CARRIER_USER" if ctx.is_carrier else "MANUAL",
            occurred_at=attempted_at,
            recorded_by=ctx.user_id,
            location_text=data.get("declared_location_text"),
            notes=_tracking_note(result, attempt, delivered_total),
        )
        if delivered_total > 0:
            shipments._order_event(
                order,
                "shipment_delivered",
                ctx.user_id,
                shipment,
                notes=None,
                attempt_number=attempt.attempt_number,
                result=result,
                partial=shipment.status != "DELIVERED",
                quantity=fmt(delivered_total),
                pending=fmt(pending_before - delivered_total),
            )

        evidences = _store_evidences(ctx, shipment, attempt.id, staged)
        events = _Events()
        events.add(
            EVENT_ATTEMPT_RECORDED,
            ctx.user_id,
            shipment.customer_id,
            {
                "attempt_id": attempt.id,
                "number": attempt.number,
                "attempt_number": attempt.attempt_number,
                "shipment_id": shipment.id,
                "shipment_number": shipment.number,
                "tracking_code": shipment.tracking_code,
                "order_id": shipment.order_id,
                "result": result,
                "failure_reason": attempt.failure_reason,
                "receiver_name": attempt.receiver_name,
                "previous_status": previous_status,
                "status": shipment.status,
                "delivered_quantity": fmt(delivered_total),
                "pending_quantity": fmt(pending_before - delivered_total),
                "items": [
                    {"shipment_item_id": item_id, "delivered_quantity": fmt(quantity)}
                    for item_id, quantity in delivered.items()
                ],
                "evidences": [_evidence_payload(evidence) for evidence in evidences],
                "recorded_by_carrier_user": ctx.is_carrier,
                "declared_location": attempt.declared_latitude is not None,
                "idempotency_key": key,
            },
        )
        attempt_id = attempt.id
        emit(
            "delivery.recorded",
            shipment.customer_id,
            "delivery_attempt",
            attempt_id,
            {
                "attempt_id": attempt_id,
                "number": attempt.number,
                "shipment_id": shipment.id,
                "shipment_number": shipment.number,
                "result": result,
                "status": shipment.status,
            },
        )
        db.session.commit()
    except _Replay:
        raise
    except Exception:
        db.session.rollback()
        _discard(staged)
        raise
    events.record()
    return _reload_attempt(ctx, attempt_id)


def _store_evidences(
    ctx: AuthContext, shipment: Shipment, attempt_id: uuid.UUID, staged: list[_StoredFile]
) -> list[DeliveryEvidence]:
    """Write the files (before the commit; the caller removes them if the transaction fails) and
    add their rows."""
    rows: list[DeliveryEvidence] = []
    for item in staged:
        item.stored_name, item.path = uploads.store_upload(EVIDENCE_AREA, item.upload)
        row = _evidence_row(ctx, shipment, attempt_id, item)
        db.session.add(row)
        rows.append(row)
    db.session.flush()
    return rows


# =========================================================================== evidences
def add_evidence(
    ctx: AuthContext, attempt_id: uuid.UUID, form: Any, upload: Any
) -> DeliveryEvidence:
    _require_recorder(ctx)
    attempt, visible = _visible_attempt(ctx, attempt_id)
    if not _can_record(ctx, visible):
        raise scope_violation()
    if attempt.recorded_by_id != ctx.user_id and not (
        ctx.is_internal and ctx.can_access(MANAGE, visible.customer_id)
    ):
        raise ForbiddenError(
            "Solo quien registró el intento (o deliveries.manage) agrega evidencias.",
            code="forbidden",
            details={"required_permissions": [MANAGE]},
        )
    fields = _load_form(form)
    captured_at = _check_captured_at(fields.get("captured_at"), "")
    validated = _validate_evidence_file(upload, fields["evidence_type"], "")
    staged = _StoredFile(
        validated,
        fields["evidence_type"],
        fields.get("description"),
        captured_at,
        fields.get("declared_latitude"),
        fields.get("declared_longitude"),
    )
    try:
        # Lock the attempt row: serializes with the voiding of its evidences.
        db.session.scalar(
            sa.select(DeliveryAttempt.id).where(DeliveryAttempt.id == attempt_id).with_for_update()
        )
        staged.stored_name, staged.path = uploads.store_upload(EVIDENCE_AREA, validated)
        row = _evidence_row(ctx, visible, attempt_id, staged)
        db.session.add(row)
        db.session.flush()
        evidence_id = row.id
        events = _Events()
        events.add(
            EVENT_EVIDENCE_ADDED,
            ctx.user_id,
            visible.customer_id,
            {
                "attempt_id": attempt_id,
                "attempt_number": attempt.attempt_number,
                "shipment_id": visible.id,
                "shipment_number": visible.number,
                **_evidence_payload(row),
            },
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        _discard([staged])
        raise
    events.record()
    db.session.expire_all()
    evidence = db.session.get(DeliveryEvidence, evidence_id)
    evidence.view_masked = _masked_view(ctx)  # type: ignore[union-attr]
    evidence.view_hide_void_reason = not ctx.is_internal  # type: ignore[union-attr]
    return evidence  # type: ignore[return-value]


def _evidence_of(attempt: DeliveryAttempt, evidence_id: uuid.UUID) -> DeliveryEvidence:
    evidence = db.session.get(DeliveryEvidence, evidence_id)
    if evidence is None or evidence.attempt_id != attempt.id:
        raise NotFoundError(EVIDENCE_NOT_FOUND)
    return evidence


@dataclass(frozen=True)
class EvidenceFile:
    path: Path
    file_name: str
    content_type: str


def evidence_file(ctx: AuthContext, attempt_id: uuid.UUID, evidence_id: uuid.UUID) -> EvidenceFile:
    attempt, shipment = _visible_attempt(ctx, attempt_id)
    evidence = _evidence_of(attempt, evidence_id)
    if evidence.voided_at is not None and not (
        ctx.is_internal and ctx.can_access(MANAGE, shipment.customer_id)
    ):
        raise NotFoundError(EVIDENCE_NOT_FOUND)
    path = uploads.stored_file_path(
        EVIDENCE_AREA, evidence.stored_name, "El archivo de la evidencia no está disponible."
    )
    return EvidenceFile(path, evidence.file_name, evidence.content_type)


def void_evidence(
    ctx: AuthContext, attempt_id: uuid.UUID, evidence_id: uuid.UUID, data: dict[str, Any]
) -> DeliveryEvidence:
    if not ctx.is_internal:
        raise ForbiddenError(INTERNAL_ONLY_MANAGE, code=INTERNAL_USER_REQUIRED)
    if not ctx.has(MANAGE):
        raise ForbiddenError(details={"required_permissions": [MANAGE]})
    attempt, shipment = _visible_attempt(ctx, attempt_id)
    if not ctx.can_access(MANAGE, shipment.customer_id):
        raise scope_violation()
    _evidence_of(attempt, evidence_id)
    try:
        # Attempt first, then its evidences: same order as the database trigger.
        db.session.scalar(
            sa.select(DeliveryAttempt.id).where(DeliveryAttempt.id == attempt_id).with_for_update()
        )
        evidence = db.session.scalar(
            sa.select(DeliveryEvidence)
            .where(DeliveryEvidence.id == evidence_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if evidence is None:  # pragma: no cover - evidences are never deleted
            raise NotFoundError(EVIDENCE_NOT_FOUND)
        if evidence.voided_at is not None:
            raise ConflictError(
                "La evidencia ya está anulada.",
                code="evidence_already_voided",
                details={"voided_at": evidence.voided_at.isoformat()},
            )
        if attempt.result in ("DELIVERED", "PARTIAL") and evidence.evidence_type in PROOF_TYPES:
            others = db.session.scalar(
                sa.select(sa.func.count(DeliveryEvidence.id)).where(
                    DeliveryEvidence.attempt_id == attempt_id,
                    DeliveryEvidence.id != evidence_id,
                    DeliveryEvidence.evidence_type.in_(PROOF_TYPES),
                    DeliveryEvidence.voided_at.is_(None),
                )
            )
            if not others:
                raise ConflictError(
                    "Es la última firma o foto válida de una entrega: no se puede anular.",
                    code="evidence_required",
                    details={"allowed_types": list(PROOF_TYPES)},
                )
        evidence.voided_at = sa.func.now()
        evidence.voided_by_id = ctx.user_id
        evidence.void_reason = data["reason"]
        db.session.flush()
        events = _Events()
        events.add(
            EVENT_EVIDENCE_VOIDED,
            ctx.user_id,
            shipment.customer_id,
            {
                "attempt_id": attempt_id,
                "attempt_number": attempt.attempt_number,
                "shipment_id": shipment.id,
                "shipment_number": shipment.number,
                "reason": data["reason"],
                **_evidence_payload(evidence),
            },
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    events.record()
    db.session.expire_all()
    voided = db.session.get(DeliveryEvidence, evidence_id)
    voided.view_masked = False  # type: ignore[union-attr]
    voided.view_hide_void_reason = False  # type: ignore[union-attr]
    return voided  # type: ignore[return-value]


# =========================================================================== reschedule
def reschedule(ctx: AuthContext, shipment_id: uuid.UUID, data: dict[str, Any]) -> dict[str, Any]:
    visible = _record_shipment(ctx, shipment_id)
    scheduled_for: date = data["scheduled_for"]
    if scheduled_for < _now().date() - timedelta(days=RESCHEDULE_TOLERANCE_DAYS):
        raise _field_error(
            "scheduled_for",
            "La fecha de reprogramación no puede ser anterior a hoy.",
            code="past_date_not_allowed",
        )
    try:
        _, shipment, items = _lock_for_write(visible)
        if shipment.status != "FAILED_DELIVERY":
            raise ConflictError(
                "Solo un envío con entrega fallida o parcial se reprograma.",
                code="shipment_not_deliverable",
                details={"status": shipment.status},
            )
        pending = sum((_pending(item) for item in items), Decimal(0))
        if pending <= 0:
            raise ConflictError(
                "El envío no tiene cantidades pendientes.",
                code="nothing_pending",
                details={"status": shipment.status},
            )
        attempts = _attempts_of(shipment.id)
        used = sum(1 for attempt in attempts if attempt.result in ("FAILED", "PARTIAL"))
        max_attempts = int(current_app.config["DELIVERY_MAX_ATTEMPTS"])
        if not attempts or used >= max_attempts:
            raise ConflictError(
                "Se alcanzó el máximo de intentos de entrega: solo corresponde devolver el envío.",
                code="max_delivery_attempts_reached",
                details={"attempts_used": used, "max_attempts": max_attempts},
            )
        last = attempts[-1]
        reschedule_row = DeliveryReschedule(
            id=uuid.uuid4(),
            shipment_id=shipment.id,
            customer_id=shipment.customer_id,
            from_attempt_id=last.id,
            scheduled_for=scheduled_for,
            reason=data.get("reason"),
            recorded_by_id=ctx.user_id,
        )
        db.session.add(reschedule_row)
        db.session.flush()
        shipment.status = "OUT_FOR_DELIVERY"
        shipment.updated_by_id = ctx.user_id
        db.session.flush()
        note = f"Reprogramada para el {scheduled_for.isoformat()}."
        if data.get("reason"):
            note += f" {data['reason']}"
        shipments._add_tracking_event(
            shipment,
            "OUT_FOR_DELIVERY",
            source="CARRIER_USER" if ctx.is_carrier else "MANUAL",
            recorded_by=ctx.user_id,
            notes=note,
        )
        events = _Events()
        events.add(
            EVENT_RESCHEDULED,
            ctx.user_id,
            shipment.customer_id,
            {
                "reschedule_id": reschedule_row.id,
                "shipment_id": shipment.id,
                "shipment_number": shipment.number,
                "tracking_code": shipment.tracking_code,
                "from_attempt_id": last.id,
                "from_attempt_number": last.attempt_number,
                "scheduled_for": scheduled_for,
                "reason": data.get("reason"),
                "pending_quantity": fmt(pending),
                "attempts_used": used,
                "max_attempts": max_attempts,
            },
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    events.record()
    return _reload_delivery(ctx, shipment_id)


def delivery_for_response(ctx: AuthContext, shipment_id: uuid.UUID) -> dict[str, Any]:
    """Public alias used by routes after a write."""
    return _reload_delivery(ctx, shipment_id)
