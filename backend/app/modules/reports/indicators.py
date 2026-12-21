"""Operational indicators (contract section 7), computed with SQL aggregates over real data.

Rules: no sample -> ``value: null`` and ``available: false`` (never 0 nor an estimate). Dates are
UTC days, inclusive. Milestones that have no dedicated column are derived from the append-only
histories (see ``basis`` of every indicator and ``docs/etapa10-hitos-datos.md``).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import aliased

from app.core.permissions import AuthContext
from app.extensions import db
from app.modules.deliveries.models import DeliveryAttempt
from app.modules.incidents.models import Incident, IncidentType
from app.modules.inventory.models import InventoryMovement
from app.modules.orders.models import OrderEvent
from app.modules.picking.models import PickingOrder
from app.modules.receipts.models import Receipt, ReceiptOrder
from app.modules.reports.filters import READ, Filters, resolve_filters
from app.modules.shipments.models import Shipment, ShipmentTrackingEvent

DISPATCHED_STATUSES = (
    "DISPATCHED",
    "IN_TRANSIT",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "FAILED_DELIVERY",
    "RETURNED",
)


def _num(value: Any) -> float | None:
    return None if value is None else round(float(Decimal(value)), 4)


def _indicator(
    f: Filters,
    *,
    code: str,
    name: str,
    unit: str,
    formula: str,
    basis: str,
    sample_size: int,
    numerator: Any = None,
    denominator: Any = None,
    value: Any = None,
    note: str | None = None,
    empty_note: str = "Sin datos suficientes en el período seleccionado.",
    breakdown: dict[str, int] | None = None,
) -> dict[str, Any]:
    available = sample_size > 0 and value is not None
    result: dict[str, Any] = {
        "code": code,
        "name": name,
        "value": round(float(value), 2) if available else None,
        "unit": unit,
        "formula": formula,
        "numerator": _num(numerator) if available else None,
        "denominator": _num(denominator) if available else None,
        "sample_size": int(sample_size),
        "period": {"date_from": f.date_from, "date_to": f.date_to},
        "available": available,
        "basis": basis,
        "note": note if available else (f"{empty_note} {note}" if note else empty_note),
    }
    if breakdown is not None:
        result["breakdown"] = breakdown if available else {}
    return result


def _hours_stats(stmt_seconds: Any, stmt_from: Any, conditions: list[Any]) -> tuple[int, Any]:
    """``(sample size, total hours)`` of the interval ``stmt_seconds`` (an ``epoch`` expression)."""
    row = db.session.execute(
        sa.select(sa.func.count(), sa.func.sum(stmt_seconds) / 3600)
        .select_from(stmt_from)
        .where(*conditions)
    ).one()
    return int(row[0]), row[1]


def _average(f: Filters, total_hours: Any, sample: int, **meta: Any) -> dict[str, Any]:
    value = None if not sample or total_hours is None else Decimal(total_hours) / sample
    return _indicator(
        f,
        unit="horas",
        sample_size=sample,
        numerator=total_hours,
        denominator=sample,
        value=value,
        **meta,
    )


def _receipt_time(f: Filters) -> dict[str, Any]:
    last = (
        sa.select(
            Receipt.receipt_order_id.label("receipt_order_id"),
            sa.func.max(Receipt.received_at).label("done_at"),
        )
        .where(*f.conditions(Receipt.customer_id))
        .group_by(Receipt.receipt_order_id)
        .subquery("last_receipt")
    )
    source = sa.join(ReceiptOrder, last, last.c.receipt_order_id == ReceiptOrder.id)
    conditions = [
        ReceiptOrder.status.in_(("RECEIVED", "CLOSED")),
        last.c.done_at >= ReceiptOrder.created_at,
        *f.conditions(ReceiptOrder.customer_id, last.c.done_at),
    ]
    sample, hours = _hours_stats(
        sa.extract("epoch", last.c.done_at - ReceiptOrder.created_at), source, conditions
    )
    return _average(
        f,
        hours,
        sample,
        code="avg_receipt_time",
        name="Tiempo promedio de recepción",
        formula="promedio(última recepción - creación de la orden de recepción)",
        basis=(
            "receipt_orders.created_at -> MAX(receipts.received_at) de la orden, para órdenes "
            "RECEIVED o CLOSED; el período se aplica a la fecha de la última recepción. No existe "
            "un hito 'completada' en la orden de recepción (receipt_orders no tiene completed_at)."
        ),
        note=(
            "Las órdenes CLOSED (cierre administrativo, posible con faltantes) cuentan hasta su "
            "última recepción."
        ),
    )


def _picking_time(f: Filters) -> dict[str, Any]:
    p = PickingOrder
    conditions = [
        p.status == "COMPLETED",
        p.completed_at >= p.created_at,
        *f.conditions(p.customer_id, p.completed_at),
    ]
    sample, hours = _hours_stats(sa.extract("epoch", p.completed_at - p.created_at), p, conditions)
    return _average(
        f,
        hours,
        sample,
        code="avg_picking_time",
        name="Tiempo promedio de preparación",
        formula="promedio(completado - creado) de órdenes de picking COMPLETED",
        basis=(
            "picking_orders.created_at -> picking_orders.completed_at (status COMPLETED); el "
            "período se aplica a completed_at."
        ),
    )


def _prepared_subquery(f: Filters) -> Any:
    return (
        sa.select(
            OrderEvent.order_id.label("order_id"),
            sa.func.min(OrderEvent.created_at).label("prepared_at"),
        )
        .where(
            OrderEvent.event_type == "picking_completed",
            OrderEvent.to_status == "PICKED",
            *f.conditions(OrderEvent.customer_id),
        )
        .group_by(OrderEvent.order_id)
        .subquery("prepared")
    )


def _dispatch_time(f: Filters) -> dict[str, Any]:
    prepared = _prepared_subquery(f)
    s = Shipment
    source = sa.join(s, prepared, prepared.c.order_id == s.order_id)
    conditions = [
        s.status.in_(DISPATCHED_STATUSES),
        s.dispatched_at >= prepared.c.prepared_at,
        *f.conditions(s.customer_id, s.dispatched_at),
    ]
    sample, hours = _hours_stats(
        sa.extract("epoch", s.dispatched_at - prepared.c.prepared_at), source, conditions
    )
    return _average(
        f,
        hours,
        sample,
        code="avg_dispatch_time",
        name="Tiempo promedio de despacho",
        formula="promedio(despacho del envío - pedido preparado)",
        basis=(
            "Pedido preparado = primer order_events.created_at con event_type "
            "'picking_completed' y to_status 'PICKED' (orders no tiene prepared_at); fin = "
            "shipments.dispatched_at. Por envío; el período se aplica a dispatched_at; se "
            "descartan envíos con despacho anterior al hito."
        ),
        note="Pedidos con varios envíos: todos miden desde la primera vez que quedó preparado.",
    )


def _delivered_subquery(f: Filters) -> Any:
    return (
        sa.select(
            ShipmentTrackingEvent.shipment_id.label("shipment_id"),
            sa.func.max(ShipmentTrackingEvent.occurred_at).label("delivered_at"),
        )
        .where(
            ShipmentTrackingEvent.status == "DELIVERED",
            *f.conditions(ShipmentTrackingEvent.customer_id),
        )
        .group_by(ShipmentTrackingEvent.shipment_id)
        .subquery("delivered")
    )


def _delivery_time(f: Filters) -> dict[str, Any]:
    delivered = _delivered_subquery(f)
    s = Shipment
    source = sa.join(s, delivered, delivered.c.shipment_id == s.id)
    conditions = [
        s.status == "DELIVERED",
        s.dispatched_at.is_not(None),
        delivered.c.delivered_at >= s.dispatched_at,
        *f.conditions(s.customer_id, delivered.c.delivered_at),
    ]
    sample, hours = _hours_stats(
        sa.extract("epoch", delivered.c.delivered_at - s.dispatched_at), source, conditions
    )
    return _average(
        f,
        hours,
        sample,
        code="avg_delivery_time",
        name="Tiempo promedio de entrega",
        formula="promedio(entregado - despachado) de envíos DELIVERED",
        basis=(
            "shipments.dispatched_at -> MAX(shipment_tracking_events.occurred_at) con status "
            "'DELIVERED' (shipments no tiene delivered_at); el período se aplica a la fecha de "
            "entrega."
        ),
    )


def _success_rate(f: Filters) -> dict[str, Any]:
    delivered = _delivered_subquery(f)
    s = Shipment
    delivered_count = int(
        db.session.scalar(
            sa.select(sa.func.count())
            .select_from(sa.join(s, delivered, delivered.c.shipment_id == s.id))
            .where(s.status == "DELIVERED", *f.conditions(s.customer_id, delivered.c.delivered_at))
        )
        or 0
    )
    returned_count = int(
        db.session.scalar(
            sa.select(sa.func.count()).where(
                s.status == "RETURNED", *f.conditions(s.customer_id, s.returned_at)
            )
        )
        or 0
    )
    sample = delivered_count + returned_count
    return _indicator(
        f,
        code="delivery_success_rate",
        name="Tasa de entregas exitosas",
        unit="%",
        formula="DELIVERED / (DELIVERED + RETURNED) * 100, envíos finalizados en el período",
        basis=(
            "Entregado = envío DELIVERED con evento de seguimiento DELIVERED en el período; "
            "devuelto = envío RETURNED con shipments.returned_at en el período. FAILED_DELIVERY "
            "no es final y se excluye."
        ),
        sample_size=sample,
        numerator=delivered_count,
        denominator=sample,
        value=(Decimal(delivered_count) * 100 / sample) if sample else None,
    )


def _partial_rate(f: Filters) -> dict[str, Any]:
    a = DeliveryAttempt
    per_shipment = (
        sa.select(
            a.shipment_id.label("shipment_id"),
            sa.func.bool_or(a.result == "PARTIAL").label("has_partial"),
        )
        .where(*f.conditions(a.customer_id, a.attempted_at))
        .group_by(a.shipment_id)
        .subquery("per_shipment")
    )
    row = db.session.execute(
        sa.select(sa.func.count(), sa.func.count().filter(per_shipment.c.has_partial)).select_from(
            per_shipment
        )
    ).one()
    total, partial = int(row[0]), int(row[1])
    return _indicator(
        f,
        code="partial_delivery_rate",
        name="Tasa de entregas parciales",
        unit="%",
        formula="envíos con ≥1 intento PARTIAL / envíos con ≥1 intento * 100",
        basis=(
            "delivery_attempts con attempted_at en el período, agrupados por envío. Los intentos "
            "son inmutables y no tienen estado de anulación."
        ),
        sample_size=total,
        numerator=partial,
        denominator=total,
        value=(Decimal(partial) * 100 / total) if total else None,
    )


def _incidents_by_period(f: Filters) -> dict[str, Any]:
    rows = db.session.execute(
        sa.select(IncidentType.name, sa.func.count())
        .select_from(Incident)
        .join(IncidentType, IncidentType.id == Incident.type_id)
        .where(*f.conditions(Incident.customer_id, Incident.created_at))
        .group_by(IncidentType.name)
        .order_by(IncidentType.name)
    ).all()
    breakdown = {name: int(count) for name, count in rows}
    total = sum(breakdown.values())
    return _indicator(
        f,
        code="incidents_by_period",
        name="Incidencias del período",
        unit="cantidad",
        formula="conteo de incidencias creadas en el período, desglosado por tipo",
        basis="incidents.created_at en el período; tipo = incident_types.name.",
        sample_size=total,
        numerator=total,
        value=total if total else None,
        empty_note="Sin incidencias creadas en el período seleccionado.",
        breakdown=breakdown,
    )


def _inventory_accuracy(f: Filters) -> dict[str, Any]:
    m = InventoryMovement
    reversal = aliased(InventoryMovement)
    base = f.conditions(m.customer_id, m.created_at)
    moved, count = db.session.execute(
        sa.select(sa.func.coalesce(sa.func.sum(m.quantity), 0), sa.func.count()).where(
            m.movement_type != "REVERSAL", *base
        )
    ).one()
    adjusted = db.session.scalar(
        sa.select(sa.func.coalesce(sa.func.sum(m.quantity), 0)).where(
            m.movement_type == "ADJUSTMENT",
            ~sa.exists().where(reversal.reverses_movement_id == m.id),
            *base,
        )
    )
    moved, adjusted = Decimal(moved), Decimal(adjusted or 0)
    return _indicator(
        f,
        code="inventory_accuracy",
        name="Exactitud de inventario (proxy)",
        unit="%",
        formula="(1 - unidades ajustadas / unidades movidas) * 100",
        basis=(
            "inventory_movements del período: ajustadas = suma de quantity de movimientos "
            "ADJUSTMENT no revertidos; movidas = suma de quantity de todos los movimientos "
            "excepto REVERSAL."
        ),
        sample_size=int(count),
        numerator=adjusted,
        denominator=moved,
        value=((1 - adjusted / moved) * 100) if moved > 0 else None,
        note=(
            "Proxy basado en ajustes registrados, NO en conteos físicos o cíclicos (el modelo no "
            "los tiene). Suma cantidades de distintas unidades de medida."
        ),
    )


INDICATORS = (
    _receipt_time,
    _picking_time,
    _dispatch_time,
    _delivery_time,
    _success_rate,
    _partial_rate,
    _incidents_by_period,
    _inventory_accuracy,
)


def list_indicators(ctx: AuthContext, args: dict[str, Any]) -> list[dict[str, Any]]:
    f = resolve_filters(ctx, args, READ)
    return [indicator(f) for indicator in INDICATORS]
