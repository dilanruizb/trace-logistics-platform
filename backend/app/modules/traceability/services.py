"""Traceability: timelines (order / receipt / shipment), trajectories (product / lot / serial) and
the search of direct accesses.

Everything is built from the transactional histories of PostgreSQL (see ``builders``). Scope rules:

- ``traceability.read`` + the customer scope of the permission: a record outside the scope is a
  **404** (never reveals its existence); every branch of the UNION also filters by the
  ``customer_id`` of the root record.
- Customer users never receive actors, internal notes/reasons, location codes (only the
  warehouse code), dispatch data or internal incident events. Carrier users have no access.
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from typing import Any

import sqlalchemy as sa

from app.core.errors import ForbiddenError, NotFoundError, ValidationError, field_error
from app.core.permissions import AuthContext
from app.core.schemas import like_pattern
from app.core.tenancy import apply_customer_filter
from app.extensions import db
from app.modules.customers.models import Customer
from app.modules.deliveries.models import DeliveryAttempt
from app.modules.incidents.models import Incident
from app.modules.inventory.models import InventoryBalance
from app.modules.lots.models import Lot, Serial
from app.modules.orders.models import Order, OrderLine
from app.modules.picking.models import PickingOrder
from app.modules.products.models import Product, ProductIdentifier
from app.modules.receipts.models import Receipt, ReceiptDiscrepancy, ReceiptOrder
from app.modules.shipments.models import Shipment
from app.modules.traceability import builders
from app.modules.users.models import User
from app.modules.warehouses.models import Location, Warehouse

READ = "traceability.read"
SEARCH_LIMIT_PER_TYPE = 8

# Accepted values of the ``kind`` path segment (API values + the Spanish aliases of the UI).
TIMELINE_KINDS = {
    "order": "order",
    "pedido": "order",
    "receipt": "receipt",
    "recepcion": "receipt",
    "recepción": "receipt",
    "shipment": "shipment",
    "envio": "shipment",
    "envío": "shipment",
}


# --------------------------------------------------------------------------------------------- #
# Access
# --------------------------------------------------------------------------------------------- #
def _guard(ctx: AuthContext) -> None:
    """Carrier users have no traceability access (even if a role grants the permission)."""
    if ctx.is_carrier:
        raise ForbiddenError("Los usuarios de transportista no tienen acceso a la trazabilidad.")


def _in_scope(ctx: AuthContext, customer_id: uuid.UUID | None, what: str) -> None:
    if customer_id is None or not ctx.can_access(READ, customer_id):
        raise NotFoundError(f"{what} no existe.")


# --------------------------------------------------------------------------------------------- #
# Texts (Spanish). The SQL side emits a ``code``; titles and descriptions are made here.
# --------------------------------------------------------------------------------------------- #
STATUS_ES = {
    "AVAILABLE": "Disponible",
    "BLOCKED": "Bloqueado",
    "INSPECTION": "En inspección",
    "IN_TRANSIT": "En tránsito",
    "PENDING": "Pendiente",
    "READY": "Listo",
    "DRAFT": "Borrador",
    "SUBMITTED": "Enviado",
    "BACKORDERED": "Pendiente de stock",
    "PARTIALLY_RESERVED": "Reservado parcialmente",
    "RESERVED": "Reservado",
    "APPROVED": "Aprobado",
    "REJECTED": "Rechazado",
    "CONVERTED": "Convertido",
    "CANCELLED": "Cancelado",
    "CONFIRMED": "Confirmado",
    "ALLOCATED": "Reservado",
    "PARTIALLY_ALLOCATED": "Reservado parcialmente",
    "IN_PICKING": "En preparación",
    "PICKING": "En preparación",
    "PICKED": "Preparado",
    "PARTIALLY_PICKED": "Preparado parcialmente",
    "SHIPPED": "Enviado",
    "PARTIALLY_SHIPPED": "Enviado parcialmente",
    "DISPATCHED": "Despachado",
    "OUT_FOR_DELIVERY": "En reparto",
    "DELIVERED": "Entregado",
    "PARTIALLY_DELIVERED": "Entregado parcialmente",
    "FAILED_DELIVERY": "Entrega fallida",
    "RETURNED": "Devuelto",
    "CLOSED": "Cerrado",
    "SHORT_CLOSED": "Cerrado con faltante",
    "OPEN": "Abierta",
    "IN_ANALYSIS": "En análisis",
    "ASSIGNED": "Asignada",
    "IN_RESOLUTION": "En resolución",
    "RESOLVED": "Resuelta",
    "REOPENED": "Reabierta",
    "IN_PROGRESS": "En curso",
    "COMPLETED": "Completada",
    "RECEIVED": "Recibida",
    "PARTIALLY_RECEIVED": "Recibida parcialmente",
    "ACTIVE": "Activo",
    "INACTIVE": "Inactivo",
}
DISCREPANCY_TYPES_ES = {
    "SHORTAGE": "faltante",
    "OVERAGE": "excedente",
    "DAMAGED": "dañado",
    "UNEXPECTED_PRODUCT": "producto no esperado",
}
HELD_ES = {"INSPECTION": "en inspección", "BLOCKED": "bloqueado"}
MOVEMENT_ES = {
    "RECEIPT": "Ingreso por recepción",
    "ISSUE": "Egreso de stock",
    "ADJUSTMENT": "Ajuste de inventario",
    "RELOCATION": "Reubicación",
    "STATUS_CHANGE": "Cambio de estado de stock",
    "TRANSFER_OUT": "Salida por transferencia",
    "TRANSFER_IN": "Entrada por transferencia",
    "REVERSAL": "Reversión de movimiento",
    "SHIPMENT_OUT": "Salida por despacho",
    "RETURN_IN": "Reingreso por devolución",
}
ORDER_EVENT_ES = {
    "created": "Pedido creado",
    "picking_created": "Orden de preparación creada",
    "picking_line_confirmed": "Línea de preparación confirmada",
    "picking_completed": "Preparación completada",
    "picking_difference": "Diferencia de preparación",
    "picking_difference_reviewed": "Diferencia de preparación revisada",
    "shipment_created": "Envío creado",
    "shipment_ready": "Envío listo para despachar",
    "shipment_dispatched": "Envío despachado",
    "shipment_delivered": "Envío entregado",
    "shipment_returned": "Envío devuelto",
    "short_closed": "Pedido cerrado con faltante",
    "cancelled": "Pedido cancelado",
}
INCIDENT_EVENT_ES = {
    "CREATED": "registrada",
    "STATUS_CHANGED": "cambió de estado",
    "ASSIGNED": "asignada",
    "REASSIGNED": "reasignada",
    "PRIORITY_CHANGED": "cambió de prioridad",
    "COMMENT_ADDED": "recibió un comentario",
    "EVIDENCE_ADDED": "recibió una evidencia",
    "EVIDENCE_VOIDED": "anuló una evidencia",
    "RESOLVED": "resuelta",
    "CLOSED": "cerrada",
    "REOPENED": "reabierta",
}
EVIDENCE_ES = {"SIGNATURE": "Firma", "PHOTO": "Foto", "DOCUMENT": "Documento"}
TRACKING_SOURCE_ES = {
    "MANUAL": "manual",
    "CARRIER_USER": "usuario del transportista",
    "CARRIER_API": "API del transportista",
    "SYSTEM": "sistema",
}

SIMPLE_TITLES = {
    "request.created": "Solicitud {ref} creada",
    "request.submitted": "Solicitud {ref} enviada a aprobación",
    "approval.approved": "Solicitud {ref} aprobada",
    "approval.rejected": "Solicitud {ref} rechazada",
    "approval.auto_approved": "Solicitud {ref} aprobada automáticamente",
    "reservation.created": "Reserva {ref} creada",
    "reservation.released": "Reserva {ref} liberada",
    "reservation.consumed": "Reserva {ref} consumida",
    "picking.started": "Preparación iniciada",
    "picking.cancelled": "Preparación cancelada",
    "picking.picked": "Línea preparada",
    "picking.short": "Línea preparada con faltante",
    "picking.partial": "Línea preparada parcialmente",
    "dispatch.confirmed": "Despacho {ref} confirmado",
    "dispatch.shipped": "Despachado en el envío {ref}",
    "delivery.DELIVERED": "Entrega realizada",
    "delivery.PARTIAL": "Entrega parcial",
    "delivery.FAILED": "Intento de entrega fallido",
    "delivery.item_delivered": "Entregado en el envío {ref}",
    "delivery.rescheduled": "Entrega reprogramada",
    "evidence.added": "Evidencia de entrega registrada",
    "evidence.voided": "Evidencia de entrega anulada",
    "receipt_order.created": "Orden de recepción {ref} creada",
    "receipt_order.closed": "Orden de recepción {ref} cerrada",
    "receipt_order.cancelled": "Orden de recepción {ref} cancelada",
    "receipt.registered": "Recepción {ref} registrada",
    "receipt.line": "Recibido en la recepción {ref}",
    "receipt.serial": "Serie recibida en la recepción {ref}",
    "receipt.serial_damaged": "Serie recibida con daño en la recepción {ref}",
    "discrepancy.resolved": "Discrepancia {ref} resuelta",
    "shipment.created": "Envío {ref} creado",
    "shipment.dispatched": "Envío {ref} despachado",
    "shipment.cancelled": "Envío {ref} cancelado",
    "shipment.returned": "Envío {ref} devuelto",
    "package.created": "Paquete {package} agregado",
    "incident.reported": "Incidencia {ref} registrada",
    "incident.resolved": "Incidencia {ref} resuelta",
    "incident.closed": "Incidencia {ref} cerrada",
    "order.line_requested": "Solicitado en el pedido {ref}",
}


class _Fmt(defaultdict):
    def __missing__(self, key: str) -> str:
        return ""


def _status(value: Any) -> str:
    return STATUS_ES.get(str(value), str(value)) if value else ""


def _transition(data: dict[str, Any]) -> str | None:
    old, new = data.get("from_status"), data.get("to_status")
    if old and new:
        return f"{_status(old)} → {_status(new)}"
    if new:
        return f"Estado: {_status(new)}"
    return None


def _join(*parts: Any) -> str | None:
    text = " · ".join(str(part) for part in parts if part)
    return text or None


def _qty(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal(0)


def _describe(code: str, ref: str | None, data: dict[str, Any]) -> tuple[str, str | None]:
    """Spanish ``(title, description)`` of an event from its ``code`` and ``data``."""
    fmt = _Fmt(str, {**{k: v for k, v in data.items() if v is not None}, "ref": ref or ""})

    if code.startswith("order_event."):
        event_type = code.split(".", 1)[1]
        title = ORDER_EVENT_ES.get(event_type, event_type.replace("_", " ").capitalize())
        if event_type.startswith("shipment_") and ref:
            title = f"{title} ({ref})"
        details = data.get("details") or {}
        extra = None
        if event_type == "picking_completed":
            extra = _join(
                f"Preparado: {details.get('picked')}" if details.get("picked") else None,
                f"Faltante: {details.get('short')}" if _qty(details.get("short")) > 0 else None,
            )
        elif event_type == "shipment_delivered" and details.get("partial"):
            extra = _join("Entrega parcial", f"Pendiente: {details.get('pending')}")
        return title, _join(_transition(data), extra, data.get("notes"))

    if code.startswith("movement."):
        movement_type = code.split(".", 1)[1]
        title = MOVEMENT_ES.get(movement_type, f"Movimiento {movement_type}")
        status = None
        if data.get("from_status") or data.get("to_status"):
            old, new = _status(data.get("from_status")), _status(data.get("to_status"))
            status = f"{old or '—'} → {new or '—'}"
        where = None
        if data.get("from_location") or data.get("to_location"):
            where = f"{data.get('from_location') or '—'} → {data.get('to_location') or '—'}"
        reference = (
            f"Ref.: {data.get('reference_number')}" if data.get("reference_number") else None
        )
        return title, _join(status, where, data.get("reason"), reference)

    if code.startswith("incident_event."):
        event_type = code.split(".", 1)[1]
        action = INCIDENT_EVENT_ES.get(event_type, event_type.lower())
        title = f"Incidencia {ref or ''} {action}".replace("  ", " ")
        return title, _join(data.get("title"), _transition(data))

    if code.startswith("approval."):
        decision = code.split(".", 1)[1]
        title = SIMPLE_TITLES.get(code, f"Decisión de aprobación: {decision}").format_map(fmt)
        return title, _join(data.get("rejection_reason"), data.get("notes"))

    if code.startswith("tracking."):
        event_type = code.split(".", 1)[1]
        if event_type == "STATUS_CHANGE":
            title = f"Seguimiento: {_status(data.get('status'))}"
        elif event_type == "EXTERNAL_UPDATE":
            title = f"Novedad del transportista: {_status(data.get('status'))}"
        else:
            title = "Novedad de seguimiento"
        source = TRACKING_SOURCE_ES.get(str(data.get("source")))
        return title, _join(
            data.get("location_text"), data.get("notes"), f"Origen: {source}" if source else None
        )

    if code == "discrepancy.detected":
        kind = DISCREPANCY_TYPES_ES.get(str(data.get("discrepancy_type")), "")
        held = HELD_ES.get(str(data.get("held_status")))
        return (
            f"Discrepancia {ref or ''} detectada" + (f": {kind}" if kind else ""),
            f"Cantidad {held}" if held else "Cantidad no disponible",
        )

    title = SIMPLE_TITLES.get(code)
    title = title.format_map(fmt).strip() if title else code.replace(".", " ").replace("_", " ")

    if code == "request.created":
        return title, _join(f"Prioridad: {data.get('priority')}" if data.get("priority") else None)
    if code == "request.submitted":
        return title, None
    if code in ("delivery.DELIVERED", "delivery.PARTIAL", "delivery.FAILED"):
        return title, _join(
            f"Intento {data.get('attempt_number')}" if data.get("attempt_number") else None,
            f"Recibió: {data.get('receiver_name')}" if data.get("receiver_name") else None,
            f"Motivo: {data.get('failure_reason')}" if data.get("failure_reason") else None,
            data.get("notes"),
        )
    if code == "delivery.item_delivered":
        return title, _join(
            f"Intento {data.get('attempt_number')}" if data.get("attempt_number") else None,
            f"Recibió: {data.get('receiver_name')}" if data.get("receiver_name") else None,
        )
    if code == "delivery.rescheduled":
        return title, _join(
            f"Para el {data.get('scheduled_for')}" if data.get("scheduled_for") else None,
            data.get("reason"),
        )
    if code in ("evidence.added", "evidence.voided"):
        label = EVIDENCE_ES.get(str(data.get("evidence_type")), data.get("evidence_type"))
        return title, _join(
            label,
            f"Intento {data.get('attempt')}" if data.get("attempt") else None,
            data.get("void_reason"),
        )
    if code == "receipt_order.created":
        return title, _join(
            f"Proveedor: {data.get('supplier_name')}" if data.get("supplier_name") else None,
            f"Fecha esperada: {data.get('expected_date')}" if data.get("expected_date") else None,
        )
    if code in ("receipt_order.closed", "receipt_order.cancelled"):
        return title, data.get("reason")
    if code == "receipt.registered":
        return title, _join(
            f"Dañado: {data['damaged']}" if _qty(data.get("damaged")) > 0 else None,
            f"Excedente: {data['overage']}" if _qty(data.get("overage")) > 0 else None,
            data.get("notes"),
        )
    if code == "receipt.line":
        return title, _join(
            f"Dañado: {data['damaged']}" if _qty(data.get("damaged")) > 0 else None,
            f"Aceptado: {data['accepted']}" if data.get("accepted") else None,
        )
    if code == "discrepancy.resolved":
        return title, _join(data.get("resolution"), data.get("resolution_notes"))
    if code == "shipment.created":
        return title, _join(
            f"Seguimiento: {data.get('tracking_code')}" if data.get("tracking_code") else None,
            f"Paquetes: {data.get('packages')}" if data.get("packages") else None,
        )
    if code in ("shipment.cancelled", "shipment.returned"):
        return title, data.get("reason")
    if code == "package.created":
        return title, _join(
            data.get("package_type"), f"{data['weight_kg']} kg" if data.get("weight_kg") else None
        )
    if code == "dispatch.confirmed":
        return title, _join(
            f"Patente: {data.get('vehicle_plate')}" if data.get("vehicle_plate") else None,
            f"Conductor: {data.get('driver_name')}" if data.get("driver_name") else None,
        )
    if code == "dispatch.shipped":
        return title, _join(
            f"Seguimiento: {data.get('tracking_code')}" if data.get("tracking_code") else None
        )
    if code.startswith("picking."):
        return title, _join(
            f"Pedido {data.get('order_number')}" if data.get("order_number") else None,
            f"Faltante: {data['short_quantity']}" if _qty(data.get("short_quantity")) > 0 else None,
            data.get("difference_reason"),
            data.get("reason"),
        )
    if code.startswith("reservation."):
        return title, data.get("reason")
    if code.startswith("incident."):
        return title, _join(data.get("title"), _status(data.get("status")))
    if code == "order.line_requested":
        return title, _join(
            f"Aprobado: {data['approved']}" if data.get("approved") else None,
            f"Preparado: {data['picked']}" if _qty(data.get("picked")) > 0 else None,
            f"Entregado: {data['delivered']}" if _qty(data.get("delivered")) > 0 else None,
        )
    return title, None


def _clean_data(data: Any) -> dict[str, Any]:
    if isinstance(data, str):
        import json

        data = json.loads(data)
    if not isinstance(data, dict):
        return {}
    return {key: value for key, value in data.items() if value is not None}


def _format_quantity(value: Decimal | None, code: str) -> str | None:
    if value is None or code == "delivery.FAILED":
        return None
    return f"{value:.3f}"


# --------------------------------------------------------------------------------------------- #
# Union + pagination + enrichment
# --------------------------------------------------------------------------------------------- #
def _build_page(
    ctx: AuthContext,
    branches: list[Any],
    *,
    page: int,
    page_size: int,
    descending: bool = False,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> dict[str, Any]:
    union = sa.union_all(*branches).subquery("trace_events")
    filters = [union.c.occurred_at.is_not(None)]
    if date_from is not None:
        filters.append(union.c.occurred_at >= date_from)
    if date_to is not None:
        filters.append(union.c.occurred_at < date_to)
    total = int(
        db.session.scalar(sa.select(sa.func.count()).select_from(union).where(*filters)) or 0
    )
    order = (
        (union.c.occurred_at.desc(), union.c.id.desc())
        if descending
        else (union.c.occurred_at, union.c.id)
    )
    rows = (
        db.session.execute(
            sa.select(union)
            .where(*filters)
            .order_by(*order)
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        .mappings()
        .all()
    )
    internal = ctx.is_internal
    warehouse_ids = {row["warehouse_id"] for row in rows if row["warehouse_id"]}
    actor_ids = {row["actor_id"] for row in rows if row["actor_id"]} if internal else set()
    warehouses = (
        dict(
            db.session.execute(
                sa.select(Warehouse.id, Warehouse.code).where(Warehouse.id.in_(warehouse_ids))
            ).all()
        )
        if warehouse_ids
        else {}
    )
    actors = (
        {
            user_id: f"{first} {last}".strip()
            for user_id, first, last in db.session.execute(
                sa.select(User.id, User.first_name, User.last_name).where(User.id.in_(actor_ids))
            ).all()
        }
        if actor_ids
        else {}
    )
    items = []
    for row in rows:
        data = _clean_data(row["data"])
        title, description = _describe(row["code"], row["ref_number"], data)
        actor = None
        if internal and row["actor_id"] in actors:
            actor = {"id": row["actor_id"], "full_name": actors[row["actor_id"]]}
        ref = (
            {"type": row["ref_type"], "id": row["ref_id"], "number": row["ref_number"]}
            if row["ref_type"] and row["ref_id"]
            else None
        )
        items.append(
            {
                "id": row["id"],
                "occurred_at": row["occurred_at"],
                "kind": row["kind"],
                "title": title,
                "description": description,
                "ref": ref,
                "quantity": _format_quantity(row["quantity"], row["code"]),
                "warehouse_code": warehouses.get(row["warehouse_id"]),
                "actor": actor,
                "data": {"code": row["code"], **data},
            }
        )
    return {
        "items": items,
        "page": page,
        "page_size": page_size,
        "total": total,
        "pages": math.ceil(total / page_size) if total else 0,
    }


def _ids(stmt: Any) -> list[uuid.UUID]:
    return list(db.session.scalars(stmt))


# --------------------------------------------------------------------------------------------- #
# Timelines
# --------------------------------------------------------------------------------------------- #
def timeline(
    ctx: AuthContext, kind: str, entity_id: uuid.UUID, args: dict[str, Any]
) -> dict[str, Any]:
    _guard(ctx)
    normalized = TIMELINE_KINDS.get(kind.strip().lower())
    if normalized is None:
        raise ValidationError(
            "Tipo de línea de tiempo inválido (order, receipt o shipment).",
            code="invalid_timeline_kind",
            details={"fields": field_error("kind", "Use order, receipt o shipment.")},
        )
    internal = ctx.is_internal
    if normalized == "order":
        branches = _order_branches(ctx, entity_id, internal)
    elif normalized == "receipt":
        branches = _receipt_branches(ctx, entity_id, internal)
    else:
        branches = _shipment_branches(ctx, entity_id, internal)
    return _build_page(ctx, branches, page=args["page"], page_size=args["page_size"])


def _order_branches(ctx: AuthContext, order_id: uuid.UUID, internal: bool) -> list[Any]:
    row = db.session.execute(
        sa.select(Order.id, Order.customer_id, Order.number, Order.request_id).where(
            Order.id == order_id
        )
    ).first()
    if row is None:
        raise NotFoundError("El pedido no existe.")
    _in_scope(ctx, row.customer_id, "El pedido")
    shipment_ids = _ids(sa.select(Shipment.id).where(Shipment.order_id == order_id))
    root = builders.OrderRoot(
        id=row.id,
        customer_id=row.customer_id,
        number=row.number,
        request_id=row.request_id,
        shipment_ids=shipment_ids,
        picking_ids=_ids(sa.select(PickingOrder.id).where(PickingOrder.order_id == order_id)),
        line_ids=_ids(sa.select(OrderLine.id).where(OrderLine.order_id == order_id)),
        attempt_ids=(
            _ids(sa.select(DeliveryAttempt.id).where(DeliveryAttempt.shipment_id.in_(shipment_ids)))
            if shipment_ids
            else []
        ),
        dispatch_ids=(
            _ids(
                sa.select(Shipment.dispatch_id)
                .where(Shipment.order_id == order_id, Shipment.dispatch_id.is_not(None))
                .distinct()
            )
        ),
    )
    return builders.order_branches(root, internal)


def _receipt_branches(ctx: AuthContext, entity_id: uuid.UUID, internal: bool) -> list[Any]:
    """``entity_id`` is a receipt (the usual entry point) or a receipt order: the timeline always
    covers the whole receipt order (partial receipts, discrepancies, movements, incidents)."""
    receipt = db.session.execute(
        sa.select(Receipt.customer_id, Receipt.receipt_order_id).where(Receipt.id == entity_id)
    ).first()
    if receipt is not None:
        customer_id, order_id = receipt.customer_id, receipt.receipt_order_id
    else:
        order = db.session.execute(
            sa.select(ReceiptOrder.customer_id, ReceiptOrder.id).where(ReceiptOrder.id == entity_id)
        ).first()
        if order is None:
            raise NotFoundError("La recepción no existe.")
        customer_id, order_id = order.customer_id, order.id
    _in_scope(ctx, customer_id, "La recepción")
    number = db.session.scalar(sa.select(ReceiptOrder.number).where(ReceiptOrder.id == order_id))
    root = builders.ReceiptRoot(
        receipt_order_id=order_id,
        customer_id=customer_id,
        number=number or "",
        receipt_ids=_ids(sa.select(Receipt.id).where(Receipt.receipt_order_id == order_id)),
        discrepancy_ids=_ids(
            sa.select(ReceiptDiscrepancy.id).where(ReceiptDiscrepancy.receipt_order_id == order_id)
        ),
    )
    return builders.receipt_branches(root, internal)


def _shipment_branches(ctx: AuthContext, shipment_id: uuid.UUID, internal: bool) -> list[Any]:
    row = db.session.execute(
        sa.select(Shipment.id, Shipment.customer_id, Shipment.number, Shipment.dispatch_id).where(
            Shipment.id == shipment_id
        )
    ).first()
    if row is None:
        raise NotFoundError("El envío no existe.")
    _in_scope(ctx, row.customer_id, "El envío")
    root = builders.ShipmentRoot(
        id=row.id,
        customer_id=row.customer_id,
        number=row.number,
        dispatch_id=row.dispatch_id,
        attempt_ids=_ids(
            sa.select(DeliveryAttempt.id).where(DeliveryAttempt.shipment_id == shipment_id)
        ),
    )
    return builders.shipment_branches(root, internal)


# --------------------------------------------------------------------------------------------- #
# Trajectories
# --------------------------------------------------------------------------------------------- #
def _date_range(args: dict[str, Any]) -> None:
    if args.get("date_from") and args.get("date_to") and args["date_from"] >= args["date_to"]:
        raise ValidationError(
            "El rango de fechas es inválido.",
            code="invalid_date_range",
            details={"fields": field_error("date_to", "Debe ser posterior a date_from.")},
        )


def _filter_error(field: str, message: str) -> ValidationError:
    return ValidationError(
        message, code="invalid_filter", details={"fields": field_error(field, message)}
    )


def _stock_by_location(subject: builders.Subject) -> list[dict[str, Any]]:
    B = InventoryBalance
    conditions = [
        B.customer_id == subject.customer_id,
        B.product_id == subject.product_id,
        B.quantity > 0,
    ]
    if subject.lot_id is not None:
        conditions.append(B.lot_id == subject.lot_id)
    if subject.serial_id is not None:
        conditions.append(B.serial_id == subject.serial_id)
    rows = db.session.execute(
        sa.select(
            Warehouse.code,
            Location.full_code,
            B.stock_status,
            sa.func.sum(B.quantity),
            sa.func.sum(B.reserved_quantity),
        )
        .select_from(B)
        .join(Location, Location.id == B.location_id)
        .join(Warehouse, Warehouse.id == B.warehouse_id)
        .where(*conditions)
        .group_by(Warehouse.code, Location.full_code, B.stock_status)
        .order_by(Warehouse.code, Location.full_code, B.stock_status)
    ).all()
    return [
        {
            "warehouse_code": warehouse,
            "location_code": location,
            "stock_status": status,
            "quantity": f"{quantity:.3f}",
            "reserved_quantity": f"{reserved:.3f}",
        }
        for warehouse, location, status, quantity, reserved in rows
    ]


def _owner(customer_id: uuid.UUID) -> dict[str, Any] | None:
    name = db.session.scalar(select_customer_name(customer_id))
    return {"id": customer_id, "name": name} if name is not None else None


def select_customer_name(customer_id: uuid.UUID) -> Any:
    return sa.select(Customer.business_name).where(Customer.id == customer_id)


def trajectory(
    ctx: AuthContext, subject_kind: str, subject_id: uuid.UUID, args: dict[str, Any]
) -> dict[str, Any]:
    """``subject_kind``: ``product`` | ``lot`` | ``serial``."""
    _guard(ctx)
    _date_range(args)
    internal = ctx.is_internal
    lot_arg, serial_arg = args.get("lot_id"), args.get("serial_id")

    if subject_kind == "product":
        row = db.session.execute(
            sa.select(
                Product.id, Product.customer_id, Product.sku, Product.name, Product.is_active
            ).where(Product.id == subject_id)
        ).first()
        if row is None:
            raise NotFoundError("El producto no existe.")
        _in_scope(ctx, row.customer_id, "El producto")
        subject = builders.Subject(row.customer_id, row.id)
        label, sku = row.name, row.sku
        status = "ACTIVE" if row.is_active else "INACTIVE"
    elif subject_kind == "lot":
        lot = db.session.execute(
            sa.select(
                Lot.id, Lot.customer_id, Lot.product_id, Lot.lot_code, Lot.status, Product.sku
            )
            .join(Product, Product.id == Lot.product_id)
            .where(Lot.id == subject_id)
        ).first()
        if lot is None:
            raise NotFoundError("El lote no existe.")
        _in_scope(ctx, lot.customer_id, "El lote")
        if lot_arg is not None and lot_arg != lot.id:
            raise _filter_error("lot_id", "No coincide con el lote consultado.")
        subject = builders.Subject(lot.customer_id, lot.product_id, lot_id=lot.id)
        label, sku, status = lot.lot_code, lot.sku, lot.status
    else:
        serial = db.session.execute(
            sa.select(
                Serial.id,
                Serial.customer_id,
                Serial.product_id,
                Serial.serial_number,
                Serial.status,
                Product.sku,
            )
            .join(Product, Product.id == Serial.product_id)
            .where(Serial.id == subject_id)
        ).first()
        if serial is None:
            raise NotFoundError("La serie no existe.")
        _in_scope(ctx, serial.customer_id, "La serie")
        if serial_arg is not None and serial_arg != serial.id:
            raise _filter_error("serial_id", "No coincide con la serie consultada.")
        subject = builders.Subject(serial.customer_id, serial.product_id, serial_id=serial.id)
        label, sku, status = serial.serial_number, serial.sku, serial.status

    # Optional narrowing of a product (or lot) trajectory to one of its lots / serials.
    if subject_kind in ("product", "lot") and serial_arg is not None:
        found = db.session.execute(
            sa.select(Serial.id).where(
                Serial.id == serial_arg,
                Serial.product_id == subject.product_id,
                Serial.customer_id == subject.customer_id,
            )
        ).first()
        if found is None:
            raise _filter_error("serial_id", "La serie no pertenece al producto.")
        subject.serial_id = serial_arg
    if subject_kind == "product" and lot_arg is not None:
        found = db.session.execute(
            sa.select(Lot.id).where(
                Lot.id == lot_arg,
                Lot.product_id == subject.product_id,
                Lot.customer_id == subject.customer_id,
            )
        ).first()
        if found is None:
            raise _filter_error("lot_id", "El lote no pertenece al producto.")
        subject.lot_id = lot_arg
    if subject_kind == "serial" and lot_arg is not None:
        raise _filter_error("lot_id", "No aplica a la trayectoria de una serie.")

    kinds = {args["kind"]} if args.get("kind") else set(builders.TRAJECTORY_KINDS)
    branches = builders.trajectory_branches(subject, internal, kinds)
    if not branches:  # e.g. kind=ORDER on a serial
        branches = [_empty_branch()]
    result = _build_page(
        ctx,
        branches,
        page=args["page"],
        page_size=args["page_size"],
        descending=args.get("order") == "desc",
        date_from=args.get("date_from"),
        date_to=args.get("date_to"),
    )
    summary: dict[str, Any] = {
        "subject": subject_kind,
        "label": label,
        "sku": sku,
        "product_id": subject.product_id,
        "lot_id": subject.lot_id if subject_kind == "lot" else None,
        "serial_id": subject.serial_id if subject_kind == "serial" else None,
        "status": status,
        "owner": _owner(subject.customer_id),
    }
    if internal:
        summary["stock_by_location"] = _stock_by_location(subject)
    result["summary"] = summary
    return result


def _empty_branch() -> Any:
    """A branch with the normalized shape and no rows (kind filter matched nothing)."""
    return sa.select(
        *builders.ev("none", sa.literal_column("'none'"), sa.func.now(), "NONE", "none")
    ).where(sa.false())


# --------------------------------------------------------------------------------------------- #
# Search
# --------------------------------------------------------------------------------------------- #
def search(ctx: AuthContext, q: str) -> dict[str, Any]:
    """Direct accesses (product, lot, serial, order, receipt, shipment, incident...) inside the
    caller's scope. At most ``SEARCH_LIMIT_PER_TYPE`` results per type."""
    _guard(ctx)
    pattern = like_pattern(q)
    like = {"escape": "\\"}
    items: list[dict[str, Any]] = []

    def add(rows: Any, type_: str, build: Any) -> None:
        for row in rows:
            label, number, description = build(row)
            items.append(
                {
                    "type": type_,
                    "id": row.id,
                    "label": label,
                    "number": number,
                    "description": description,
                }
            )

    def scoped(stmt: Any, column: Any) -> Any:
        return apply_customer_filter(stmt, column, ctx, READ)

    # Products by SKU / name / internal code / barcode-QR identifier.
    by_identifier = sa.select(ProductIdentifier.product_id).where(
        ProductIdentifier.value.ilike(pattern, **like), ProductIdentifier.is_active.is_(True)
    )
    products = db.session.execute(
        scoped(
            sa.select(Product.id, Product.sku, Product.name, Product.brand).where(
                sa.or_(
                    Product.sku.ilike(pattern, **like),
                    Product.name.ilike(pattern, **like),
                    Product.internal_code.ilike(pattern, **like),
                    Product.id.in_(by_identifier),
                )
            ),
            Product.customer_id,
        )
        .order_by(Product.sku)
        .limit(SEARCH_LIMIT_PER_TYPE)
    ).all()
    add(products, "PRODUCT", lambda r: (r.name, r.sku, r.brand))

    lots = db.session.execute(
        scoped(
            sa.select(Lot.id, Lot.lot_code, Product.sku, Product.name)
            .join(Product, Product.id == Lot.product_id)
            .where(Lot.lot_code.ilike(pattern, **like)),
            Lot.customer_id,
        )
        .order_by(Lot.lot_code)
        .limit(SEARCH_LIMIT_PER_TYPE)
    ).all()
    add(lots, "LOT", lambda r: (f"Lote {r.lot_code}", r.lot_code, f"{r.sku} · {r.name}"))

    serials = db.session.execute(
        scoped(
            sa.select(Serial.id, Serial.serial_number, Product.sku, Product.name)
            .join(Product, Product.id == Serial.product_id)
            .where(Serial.serial_number.ilike(pattern, **like)),
            Serial.customer_id,
        )
        .order_by(Serial.serial_number)
        .limit(SEARCH_LIMIT_PER_TYPE)
    ).all()
    add(
        serials,
        "SERIAL",
        lambda r: (f"Serie {r.serial_number}", r.serial_number, f"{r.sku} · {r.name}"),
    )

    documents: list[tuple[type, str, str, Any, str]] = [
        (Order, "ORDER", "Pedido", Order.number.ilike(pattern, **like), "status"),
        (Receipt, "RECEIPT", "Recepción", Receipt.number.ilike(pattern, **like), ""),
        (
            ReceiptOrder,
            "RECEIPT_ORDER",
            "Orden de recepción",
            ReceiptOrder.number.ilike(pattern, **like),
            "status",
        ),
        (
            Shipment,
            "SHIPMENT",
            "Envío",
            sa.or_(
                Shipment.number.ilike(pattern, **like),
                Shipment.tracking_code.ilike(pattern, **like),
            ),
            "status",
        ),
        (Incident, "INCIDENT", "Incidencia", Incident.number.ilike(pattern, **like), "status"),
    ]
    for model, type_, noun, condition, status_attr in documents:
        columns = [model.id, model.number]
        if status_attr:
            columns.append(getattr(model, status_attr).label("doc_status"))
        rows = db.session.execute(
            scoped(sa.select(*columns).where(condition), model.customer_id)
            .order_by(model.number)
            .limit(SEARCH_LIMIT_PER_TYPE)
        ).all()
        add(
            rows,
            type_,
            lambda r, noun=noun: (
                f"{noun} {r.number}",
                r.number,
                _status(getattr(r, "doc_status", None)) or None,
            ),
        )
    return {"items": items}
