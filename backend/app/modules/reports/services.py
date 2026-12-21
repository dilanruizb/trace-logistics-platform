"""Report engine: declarative catalog, filters (contract section 4), pagination, summary, export.

Every report is a ``Report`` whose ``build(filters)`` returns a SQLAlchemy ``select`` with one
labelled column per entry of ``columns``, already restricted to the caller's customers and ordered
deterministically. Aggregations run in SQL; rows are paged with LIMIT / OFFSET. Filters that do not
apply to a report are ignored and reported in ``filters_ignored``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, NamedTuple

import sqlalchemy as sa
from flask import current_app

from app.core.errors import ForbiddenError, NotFoundError, ValidationError
from app.core.events import EventStore
from app.core.permissions import AuthContext
from app.core.tenancy import require_internal
from app.extensions import db
from app.modules.carriers.models import Carrier
from app.modules.customers.models import Customer
from app.modules.deliveries.models import DeliveryAttempt, DeliveryAttemptItem
from app.modules.incidents.models import Incident, IncidentType
from app.modules.inventory.models import InventoryBalance
from app.modules.lots.models import Lot
from app.modules.orders.models import Order, OrderEvent, OrderLine
from app.modules.products.models import Product
from app.modules.receipts.models import Receipt, ReceiptDiscrepancy, ReceiptLine, ReceiptOrder
from app.modules.reports import exporters
from app.modules.reports.filters import (
    EXPORT,
    FILTER_NAMES,
    READ,
    Filters,
    resolve_filters,
    serialize_filter,
)
from app.modules.reports.models import ReportExport
from app.modules.shipments.models import Shipment, ShipmentItem, ShipmentTrackingEvent
from app.modules.warehouses.models import Location, Warehouse

EVENT_EXPORTED = "report.exported"
PHYSICAL_STATUSES = ("AVAILABLE", "BLOCKED", "INSPECTION")
OUTBOUND_TRANSIT_STATUSES = ("DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY", "FAILED_DELIVERY")
PENDING_ORDER_STATUSES = (
    "BACKORDERED",
    "PARTIALLY_RESERVED",
    "RESERVED",
    "IN_PICKING",
    "PARTIALLY_PICKED",
)


class Col(NamedTuple):
    key: str
    label: str
    type: str  # string | integer | decimal | date | datetime


@dataclass(frozen=True)
class Report:
    code: str
    name: str
    description: str
    audience: str  # internal | both
    filters: tuple[str, ...]
    columns: tuple[Col, ...]
    build: Callable[[Filters], sa.Select]
    sums: tuple[str, ...] = ()  # decimal / integer columns totalled in ``summary``
    avgs: tuple[str, ...] = ()  # decimal columns averaged in ``summary``
    group: str | None = None  # string column counted in ``summary["by_<group>"]``


def _where(stmt: sa.Select, *conditions: Any) -> sa.Select:
    conds = [c for c in conditions if c is not None]
    return stmt.where(*conds) if conds else stmt


def _eq(column: Any, value: Any) -> Any:
    return None if value is None else column == value


def _zero_sum(expr: Any) -> Any:
    return sa.func.coalesce(sa.func.sum(expr), 0)


def _hours(later: Any, earlier: Any) -> Any:
    """Hours between two timestamps, 2 decimals; NULL when negative (inconsistent data)."""
    seconds = sa.extract("epoch", later - earlier)
    return sa.case(
        (seconds >= 0, sa.func.round(sa.cast(seconds / 3600, sa.Numeric(18, 4)), 2)), else_=None
    )


# --------------------------------------------------------------------------------------------- #
# Stock
# --------------------------------------------------------------------------------------------- #
STOCK_QTY_COLUMNS = (
    Col("physical_quantity", "Existencia física", "decimal"),
    Col("available_quantity", "Disponible", "decimal"),
    Col("reserved_quantity", "Reservado", "decimal"),
    Col("blocked_quantity", "Bloqueado", "decimal"),
    Col("inspection_quantity", "En inspección", "decimal"),
    Col("in_transit_quantity", "En tránsito", "decimal"),
)
STOCK_SUMS = tuple(col.key for col in STOCK_QTY_COLUMNS)
STOCK_FILTERS = ("customer_id", "warehouse_id", "product_id")


def _stock_aggregates() -> list[Any]:
    b = InventoryBalance

    def total(condition: Any, value: Any = b.quantity) -> Any:
        return _zero_sum(sa.case((condition, value), else_=0))

    return [
        total(b.stock_status.in_(PHYSICAL_STATUSES)).label("physical_quantity"),
        total(b.stock_status == "AVAILABLE", b.quantity - b.reserved_quantity).label(
            "available_quantity"
        ),
        _zero_sum(b.reserved_quantity).label("reserved_quantity"),
        total(b.stock_status == "BLOCKED").label("blocked_quantity"),
        total(b.stock_status == "INSPECTION").label("inspection_quantity"),
        total(b.stock_status == "IN_TRANSIT").label("in_transit_quantity"),
    ]


def _stock_where(stmt: sa.Select, f: Filters) -> sa.Select:
    b = InventoryBalance
    return _where(
        stmt,
        b.quantity > 0,
        f.customer_cond(b.customer_id),
        _eq(b.warehouse_id, f.warehouse_id),
        _eq(b.product_id, f.product_id),
    )


def _build_stock_by_customer(f: Filters) -> sa.Select:
    b = InventoryBalance
    stmt = (
        sa.select(
            Customer.business_name.label("customer"),
            sa.func.count(sa.distinct(b.product_id)).label("products"),
            *_stock_aggregates(),
        )
        .select_from(b)
        .join(Customer, Customer.id == b.customer_id)
    )
    return (
        _stock_where(stmt, f)
        .group_by(Customer.id, Customer.business_name)
        .order_by(Customer.business_name, Customer.id)
    )


def _build_stock_by_warehouse(f: Filters) -> sa.Select:
    b = InventoryBalance
    stmt = (
        sa.select(
            Warehouse.code.label("warehouse_code"),
            Warehouse.name.label("warehouse"),
            Customer.business_name.label("customer"),
            *_stock_aggregates(),
        )
        .select_from(b)
        .join(Warehouse, Warehouse.id == b.warehouse_id)
        .join(Customer, Customer.id == b.customer_id)
    )
    return (
        _stock_where(stmt, f)
        .group_by(Warehouse.id, Warehouse.code, Warehouse.name, Customer.id, Customer.business_name)
        .order_by(Warehouse.code, Customer.business_name, Customer.id)
    )


def _build_stock_by_product(f: Filters) -> sa.Select:
    b = InventoryBalance
    stmt = (
        sa.select(
            Customer.business_name.label("customer"),
            Product.sku.label("sku"),
            Product.name.label("product"),
            Product.unit_of_measure.label("unit_of_measure"),
            *_stock_aggregates(),
        )
        .select_from(b)
        .join(Product, Product.id == b.product_id)
        .join(Customer, Customer.id == b.customer_id)
    )
    return (
        _stock_where(stmt, f)
        .group_by(
            Customer.id,
            Customer.business_name,
            Product.id,
            Product.sku,
            Product.name,
            Product.unit_of_measure,
        )
        .order_by(Customer.business_name, Product.sku, Product.id)
    )


def _held_stock_builder(stock_status: str) -> Callable[[Filters], sa.Select]:
    def build(f: Filters) -> sa.Select:
        b = InventoryBalance
        stmt = (
            sa.select(
                Customer.business_name.label("customer"),
                Warehouse.code.label("warehouse_code"),
                Location.full_code.label("location"),
                Product.sku.label("sku"),
                Product.name.label("product"),
                Lot.lot_code.label("lot"),
                b.quantity.label("quantity"),
                b.updated_at.label("updated_at"),
            )
            .select_from(b)
            .join(Customer, Customer.id == b.customer_id)
            .join(Warehouse, Warehouse.id == b.warehouse_id)
            .join(Location, Location.id == b.location_id)
            .join(Product, Product.id == b.product_id)
            .outerjoin(Lot, Lot.id == b.lot_id)
        )
        stmt = _where(
            stmt,
            b.stock_status == stock_status,
            b.quantity > 0,
            f.customer_cond(b.customer_id),
            _eq(b.warehouse_id, f.warehouse_id),
            _eq(b.product_id, f.product_id),
        )
        return stmt.order_by(Customer.business_name, Product.sku, Location.full_code, b.id)

    return build


HELD_COLUMNS = (
    Col("customer", "Cliente", "string"),
    Col("warehouse_code", "Almacén", "string"),
    Col("location", "Ubicación", "string"),
    Col("sku", "SKU", "string"),
    Col("product", "Producto", "string"),
    Col("lot", "Lote", "string"),
    Col("quantity", "Cantidad", "decimal"),
    Col("updated_at", "Actualizado", "datetime"),
)


# --------------------------------------------------------------------------------------------- #
# Receipts
# --------------------------------------------------------------------------------------------- #
def _build_receipts(f: Filters) -> sa.Select:
    lines = (
        sa.select(
            sa.func.count().label("line_count"),
            _zero_sum(ReceiptLine.quantity).label("received_quantity"),
            _zero_sum(ReceiptLine.damaged_quantity).label("damaged_quantity"),
            _zero_sum(ReceiptLine.accepted_quantity).label("accepted_quantity"),
        )
        .where(ReceiptLine.receipt_id == Receipt.id)
        .correlate(Receipt)
    )
    if f.product_id is not None:
        lines = lines.where(ReceiptLine.product_id == f.product_id)
    lines = lines.subquery().lateral("lines")
    stmt = (
        sa.select(
            Receipt.number.label("number"),
            ReceiptOrder.number.label("receipt_order"),
            Customer.business_name.label("customer"),
            Warehouse.code.label("warehouse_code"),
            ReceiptOrder.supplier_name.label("supplier"),
            ReceiptOrder.status.label("status"),
            Receipt.received_at.label("received_at"),
            lines.c.line_count.label("line_count"),
            lines.c.received_quantity.label("received_quantity"),
            lines.c.damaged_quantity.label("damaged_quantity"),
            lines.c.accepted_quantity.label("accepted_quantity"),
        )
        .select_from(Receipt)
        .join(ReceiptOrder, ReceiptOrder.id == Receipt.receipt_order_id)
        .join(Customer, Customer.id == Receipt.customer_id)
        .join(Warehouse, Warehouse.id == Receipt.warehouse_id)
        .join(lines, sa.true())
    )
    stmt = _where(
        stmt,
        *f.conditions(Receipt.customer_id, Receipt.received_at),
        _eq(Receipt.warehouse_id, f.warehouse_id),
        _eq(ReceiptOrder.status, f.status_upper),
        (lines.c.line_count > 0) if f.product_id is not None else None,
    )
    return stmt.order_by(Receipt.received_at.desc(), Receipt.id)


def _build_discrepancies(f: Filters) -> sa.Select:
    d = ReceiptDiscrepancy
    stmt = (
        sa.select(
            d.number.label("number"),
            d.discrepancy_type.label("discrepancy_type"),
            Customer.business_name.label("customer"),
            Warehouse.code.label("warehouse_code"),
            Product.sku.label("sku"),
            Product.name.label("product"),
            d.quantity.label("quantity"),
            d.held_status.label("held_status"),
            d.status.label("status"),
            d.resolution.label("resolution"),
            d.created_at.label("created_at"),
            d.resolved_at.label("resolved_at"),
        )
        .select_from(d)
        .join(Customer, Customer.id == d.customer_id)
        .join(Warehouse, Warehouse.id == d.warehouse_id)
        .join(Product, Product.id == d.product_id)
    )
    stmt = _where(
        stmt,
        *f.conditions(d.customer_id, d.created_at),
        _eq(d.warehouse_id, f.warehouse_id),
        _eq(d.product_id, f.product_id),
        _eq(d.status, f.status_upper),
    )
    return stmt.order_by(d.created_at.desc(), d.id)


# --------------------------------------------------------------------------------------------- #
# Orders
# --------------------------------------------------------------------------------------------- #
def _order_lines_lateral(f: Filters) -> Any:
    lines = (
        sa.select(
            sa.func.count().label("line_count"),
            _zero_sum(OrderLine.requested_quantity).label("requested_quantity"),
            _zero_sum(OrderLine.picked_quantity).label("picked_quantity"),
        )
        .where(OrderLine.order_id == Order.id)
        .correlate(Order)
    )
    if f.product_id is not None:
        lines = lines.where(OrderLine.product_id == f.product_id)
    return lines.subquery().lateral("lines")


def _prepared_at_lateral() -> Any:
    """First time the whole order was prepared: first ``picking_completed`` event with
    ``to_status = 'PICKED'`` (``orders`` has no ``prepared_at`` column)."""
    return (
        sa.select(sa.func.min(OrderEvent.created_at).label("prepared_at"))
        .where(
            OrderEvent.order_id == Order.id,
            OrderEvent.event_type == "picking_completed",
            OrderEvent.to_status == "PICKED",
        )
        .correlate(Order)
        .subquery()
        .lateral("prepared")
    )


def _orders_builder(*, prepared: bool) -> Callable[[Filters], sa.Select]:
    def build(f: Filters) -> sa.Select:
        lines = _order_lines_lateral(f)
        columns: list[Any] = [
            Order.number.label("number"),
            Customer.business_name.label("customer"),
            Order.order_type.label("order_type"),
            Order.priority.label("priority"),
            Order.status.label("status"),
            Warehouse.code.label("warehouse_code"),
            Order.required_date.label("required_date"),
            Order.created_at.label("created_at"),
        ]
        stmt_from = (
            sa.select(*columns)
            .select_from(Order)
            .join(Customer, Customer.id == Order.customer_id)
            .join(Warehouse, Warehouse.id == Order.warehouse_id)
            .join(lines, sa.true())
        )
        date_column = Order.created_at
        if prepared:
            prepared_at = _prepared_at_lateral()
            stmt_from = stmt_from.join(prepared_at, sa.true()).add_columns(
                prepared_at.c.prepared_at.label("prepared_at")
            )
            date_column = prepared_at.c.prepared_at
        stmt = stmt_from.add_columns(
            lines.c.requested_quantity.label("requested_quantity"),
            lines.c.picked_quantity.label("picked_quantity"),
        )
        stmt = _where(
            stmt,
            *f.conditions(Order.customer_id, date_column),
            (date_column.is_not(None)) if prepared else Order.status.in_(PENDING_ORDER_STATUSES),
            _eq(Order.warehouse_id, f.warehouse_id),
            _eq(Order.status, f.status_upper),
            _eq(Order.order_type, f.operation_type_upper),
            (lines.c.line_count > 0) if f.product_id is not None else None,
        )
        return stmt.order_by(date_column.desc(), Order.id)

    return build


ORDER_COLUMNS = (
    Col("number", "Pedido", "string"),
    Col("customer", "Cliente", "string"),
    Col("order_type", "Tipo", "string"),
    Col("priority", "Prioridad", "string"),
    Col("status", "Estado", "string"),
    Col("warehouse_code", "Almacén", "string"),
    Col("required_date", "Fecha requerida", "date"),
    Col("created_at", "Creado", "datetime"),
)
ORDER_QTY_COLUMNS = (
    Col("requested_quantity", "Cantidad pedida", "decimal"),
    Col("picked_quantity", "Cantidad preparada", "decimal"),
)


# --------------------------------------------------------------------------------------------- #
# Shipments / deliveries
# --------------------------------------------------------------------------------------------- #
def _build_shipments_in_transit(f: Filters) -> sa.Select:
    s = Shipment
    stmt = (
        sa.select(
            s.number.label("number"),
            s.tracking_code.label("tracking_code"),
            Order.number.label("order"),
            Customer.business_name.label("customer"),
            Carrier.name.label("carrier"),
            s.status.label("status"),
            s.destination["city"].astext.label("destination_city"),
            s.dispatched_at.label("dispatched_at"),
            s.packages_count.label("packages_count"),
            s.total_weight_kg.label("total_weight_kg"),
        )
        .select_from(s)
        .join(Order, Order.id == s.order_id)
        .join(Customer, Customer.id == s.customer_id)
        .outerjoin(Carrier, Carrier.id == s.carrier_id)
    )
    stmt = _where(
        stmt,
        *f.conditions(s.customer_id, s.dispatched_at),
        s.status.in_(OUTBOUND_TRANSIT_STATUSES),
        _eq(s.warehouse_id, f.warehouse_id),
        _eq(s.carrier_id, f.carrier_id),
        _eq(s.status, f.status_upper),
        _eq(Order.order_type, f.operation_type_upper),
        (
            sa.exists().where(
                ShipmentItem.shipment_id == s.id, ShipmentItem.product_id == f.product_id
            )
            if f.product_id is not None
            else None
        ),
    )
    return stmt.order_by(s.dispatched_at.desc(), s.id)


def _attempts_builder(*, failed: bool) -> Callable[[Filters], sa.Select]:
    def build(f: Filters) -> sa.Select:
        a = DeliveryAttempt
        columns: list[Any] = [
            a.number.label("number"),
            Shipment.number.label("shipment"),
            Order.number.label("order"),
            Customer.business_name.label("customer"),
            Carrier.name.label("carrier"),
            a.attempt_number.label("attempt_number"),
            a.attempted_at.label("attempted_at"),
        ]
        if failed:
            columns.append(a.failure_reason.label("failure_reason"))
        else:
            columns += [a.result.label("result"), a.receiver_name.label("receiver_name")]
        stmt = (
            sa.select(*columns)
            .select_from(a)
            .join(Shipment, Shipment.id == a.shipment_id)
            .join(Order, Order.id == Shipment.order_id)
            .join(Customer, Customer.id == a.customer_id)
            .outerjoin(Carrier, Carrier.id == a.carrier_id)
        )
        status_column = a.failure_reason if failed else a.result
        product_exists = None
        if f.product_id is not None:
            product_exists = sa.exists().where(
                DeliveryAttemptItem.attempt_id == a.id,
                DeliveryAttemptItem.shipment_item_id == ShipmentItem.id,
                ShipmentItem.product_id == f.product_id,
            )
        stmt = _where(
            stmt,
            *f.conditions(a.customer_id, a.attempted_at),
            (a.result == "FAILED") if failed else a.result.in_(("DELIVERED", "PARTIAL")),
            _eq(Shipment.warehouse_id, f.warehouse_id),
            _eq(a.carrier_id, f.carrier_id),
            _eq(status_column, f.status_upper),
            _eq(Order.order_type, f.operation_type_upper),
            product_exists,
        )
        return stmt.order_by(a.attempted_at.desc(), a.id)

    return build


def _build_incidents(f: Filters) -> sa.Select:
    i = Incident
    stmt = (
        sa.select(
            i.number.label("number"),
            IncidentType.name.label("type"),
            Customer.business_name.label("customer"),
            Warehouse.code.label("warehouse_code"),
            i.title.label("title"),
            i.priority.label("priority"),
            i.status.label("status"),
            i.occurred_at.label("occurred_at"),
            i.created_at.label("created_at"),
            i.resolved_at.label("resolved_at"),
        )
        .select_from(i)
        .join(IncidentType, IncidentType.id == i.type_id)
        .join(Customer, Customer.id == i.customer_id)
        .outerjoin(Warehouse, Warehouse.id == i.warehouse_id)
    )
    stmt = _where(
        stmt,
        *f.conditions(i.customer_id, i.created_at),
        _eq(i.warehouse_id, f.warehouse_id),
        _eq(i.product_id, f.product_id),
        _eq(i.status, f.status_upper),
    )
    return stmt.order_by(i.created_at.desc(), i.id)


def _build_operational_times(f: Filters) -> sa.Select:
    s = Shipment
    prepared = (
        sa.select(sa.func.min(OrderEvent.created_at).label("prepared_at"))
        .where(
            OrderEvent.order_id == s.order_id,
            OrderEvent.event_type == "picking_completed",
            OrderEvent.to_status == "PICKED",
        )
        .correlate(s)
        .subquery()
        .lateral("prepared")
    )
    delivered = (
        sa.select(sa.func.max(ShipmentTrackingEvent.occurred_at).label("delivered_at"))
        .where(
            ShipmentTrackingEvent.shipment_id == s.id, ShipmentTrackingEvent.status == "DELIVERED"
        )
        .correlate(s)
        .subquery()
        .lateral("delivered")
    )
    stmt = (
        sa.select(
            s.number.label("number"),
            Order.number.label("order"),
            Customer.business_name.label("customer"),
            Carrier.name.label("carrier"),
            s.status.label("status"),
            prepared.c.prepared_at.label("prepared_at"),
            s.dispatched_at.label("dispatched_at"),
            delivered.c.delivered_at.label("delivered_at"),
            _hours(s.dispatched_at, prepared.c.prepared_at).label("prepared_to_dispatch_hours"),
            sa.case(
                (s.status == "DELIVERED", _hours(delivered.c.delivered_at, s.dispatched_at)),
                else_=None,
            ).label("dispatch_to_delivery_hours"),
        )
        .select_from(s)
        .join(Order, Order.id == s.order_id)
        .join(Customer, Customer.id == s.customer_id)
        .outerjoin(Carrier, Carrier.id == s.carrier_id)
        .join(prepared, sa.true())
        .join(delivered, sa.true())
    )
    stmt = _where(
        stmt,
        *f.conditions(s.customer_id, s.dispatched_at),
        s.dispatched_at.is_not(None),
        _eq(s.warehouse_id, f.warehouse_id),
        _eq(s.carrier_id, f.carrier_id),
        _eq(s.status, f.status_upper),
        _eq(Order.order_type, f.operation_type_upper),
    )
    return stmt.order_by(s.dispatched_at.desc(), s.id)


# --------------------------------------------------------------------------------------------- #
# Catalog
# --------------------------------------------------------------------------------------------- #
_STOCK_PRODUCT_COLUMNS = (
    Col("customer", "Cliente", "string"),
    Col("sku", "SKU", "string"),
    Col("product", "Producto", "string"),
    Col("unit_of_measure", "Unidad", "string"),
)

REPORTS: tuple[Report, ...] = (
    Report(
        "stock_by_customer",
        "Stock por cliente",
        "Existencias actuales agrupadas por cliente (física, disponible, reservada, bloqueada, "
        "en inspección y en tránsito).",
        "internal",
        STOCK_FILTERS,
        (
            Col("customer", "Cliente", "string"),
            Col("products", "Productos", "integer"),
            *STOCK_QTY_COLUMNS,
        ),
        _build_stock_by_customer,
        sums=STOCK_SUMS,
    ),
    Report(
        "stock_by_warehouse",
        "Stock por almacén",
        "Existencias actuales agrupadas por almacén y cliente.",
        "both",
        STOCK_FILTERS,
        (
            Col("warehouse_code", "Código almacén", "string"),
            Col("warehouse", "Almacén", "string"),
            Col("customer", "Cliente", "string"),
            *STOCK_QTY_COLUMNS,
        ),
        _build_stock_by_warehouse,
        sums=STOCK_SUMS,
    ),
    Report(
        "stock_by_product",
        "Stock por producto",
        "Existencias actuales agrupadas por producto.",
        "both",
        STOCK_FILTERS,
        (*_STOCK_PRODUCT_COLUMNS, *STOCK_QTY_COLUMNS),
        _build_stock_by_product,
        sums=STOCK_SUMS,
    ),
    Report(
        "blocked_stock",
        "Stock bloqueado",
        "Saldos en estado bloqueado por ubicación, producto y lote.",
        "both",
        STOCK_FILTERS,
        HELD_COLUMNS,
        _held_stock_builder("BLOCKED"),
        sums=("quantity",),
    ),
    Report(
        "inspection_stock",
        "Stock en inspección",
        "Saldos en inspección por ubicación, producto y lote (no disponibles).",
        "both",
        STOCK_FILTERS,
        HELD_COLUMNS,
        _held_stock_builder("INSPECTION"),
        sums=("quantity",),
    ),
    Report(
        "receipts",
        "Recepciones",
        "Recepciones confirmadas del período (fecha de recepción) con cantidades por orden.",
        "both",
        ("date_from", "date_to", "customer_id", "warehouse_id", "product_id", "status"),
        (
            Col("number", "Recepción", "string"),
            Col("receipt_order", "Orden de recepción", "string"),
            Col("customer", "Cliente", "string"),
            Col("warehouse_code", "Almacén", "string"),
            Col("supplier", "Proveedor", "string"),
            Col("status", "Estado de la orden", "string"),
            Col("received_at", "Recibida", "datetime"),
            Col("line_count", "Líneas", "integer"),
            Col("received_quantity", "Cantidad recibida", "decimal"),
            Col("damaged_quantity", "Dañada", "decimal"),
            Col("accepted_quantity", "Aceptada", "decimal"),
        ),
        _build_receipts,
        sums=("received_quantity", "damaged_quantity", "accepted_quantity"),
        group="status",
    ),
    Report(
        "discrepancies",
        "Discrepancias de recepción",
        "Discrepancias detectadas al recibir (faltantes, sobrantes, daños, productos no "
        "esperados). El estado filtra por abierta/resuelta.",
        "both",
        ("date_from", "date_to", "customer_id", "warehouse_id", "product_id", "status"),
        (
            Col("number", "Discrepancia", "string"),
            Col("discrepancy_type", "Tipo", "string"),
            Col("customer", "Cliente", "string"),
            Col("warehouse_code", "Almacén", "string"),
            Col("sku", "SKU", "string"),
            Col("product", "Producto", "string"),
            Col("quantity", "Cantidad", "decimal"),
            Col("held_status", "Retenida en", "string"),
            Col("status", "Estado", "string"),
            Col("resolution", "Resolución", "string"),
            Col("created_at", "Creada", "datetime"),
            Col("resolved_at", "Resuelta", "datetime"),
        ),
        _build_discrepancies,
        sums=("quantity",),
        group="status",
    ),
    Report(
        "pending_orders",
        "Pedidos pendientes",
        "Pedidos aún no preparados por completo (pendientes de stock, reservados, en "
        "preparación). Fecha: creación del pedido.",
        "both",
        (
            "date_from",
            "date_to",
            "customer_id",
            "warehouse_id",
            "product_id",
            "status",
            "operation_type",
        ),
        (*ORDER_COLUMNS, *ORDER_QTY_COLUMNS),
        _orders_builder(prepared=False),
        sums=("requested_quantity", "picked_quantity"),
        group="status",
    ),
    Report(
        "prepared_orders",
        "Pedidos preparados",
        "Pedidos cuya preparación se completó (estado Preparado). Fecha: momento de "
        "preparación (primer evento picking_completed con destino PICKED).",
        "both",
        (
            "date_from",
            "date_to",
            "customer_id",
            "warehouse_id",
            "product_id",
            "status",
            "operation_type",
        ),
        (
            *ORDER_COLUMNS,
            Col("prepared_at", "Preparado", "datetime"),
            *ORDER_QTY_COLUMNS,
        ),
        _orders_builder(prepared=True),
        sums=("requested_quantity", "picked_quantity"),
        group="status",
    ),
    Report(
        "shipments_in_transit",
        "Envíos en tránsito",
        "Envíos despachados que aún no fueron entregados ni devueltos. Fecha: despacho.",
        "both",
        (
            "date_from",
            "date_to",
            "customer_id",
            "warehouse_id",
            "product_id",
            "status",
            "carrier_id",
            "operation_type",
        ),
        (
            Col("number", "Envío", "string"),
            Col("tracking_code", "Seguimiento", "string"),
            Col("order", "Pedido", "string"),
            Col("customer", "Cliente", "string"),
            Col("carrier", "Transportista", "string"),
            Col("status", "Estado", "string"),
            Col("destination_city", "Ciudad destino", "string"),
            Col("dispatched_at", "Despachado", "datetime"),
            Col("packages_count", "Bultos", "integer"),
            Col("total_weight_kg", "Peso (kg)", "decimal"),
        ),
        _build_shipments_in_transit,
        sums=("packages_count", "total_weight_kg"),
        group="status",
    ),
    Report(
        "deliveries",
        "Entregas",
        "Intentos de entrega completos o parciales. El estado filtra por resultado "
        "(DELIVERED o PARTIAL). Fecha: intento.",
        "both",
        (
            "date_from",
            "date_to",
            "customer_id",
            "warehouse_id",
            "product_id",
            "status",
            "carrier_id",
            "operation_type",
        ),
        (
            Col("number", "Intento", "string"),
            Col("shipment", "Envío", "string"),
            Col("order", "Pedido", "string"),
            Col("customer", "Cliente", "string"),
            Col("carrier", "Transportista", "string"),
            Col("attempt_number", "N.º de intento", "integer"),
            Col("attempted_at", "Fecha del intento", "datetime"),
            Col("result", "Resultado", "string"),
            Col("receiver_name", "Recibió", "string"),
        ),
        _attempts_builder(failed=False),
        group="result",
    ),
    Report(
        "failed_deliveries",
        "Entregas fallidas",
        "Intentos de entrega fallidos. El estado filtra por motivo de falla (ABSENT, "
        "WRONG_ADDRESS, REFUSED, ADDRESS_INACCESSIBLE, CLOSED, OTHER).",
        "both",
        (
            "date_from",
            "date_to",
            "customer_id",
            "warehouse_id",
            "product_id",
            "status",
            "carrier_id",
            "operation_type",
        ),
        (
            Col("number", "Intento", "string"),
            Col("shipment", "Envío", "string"),
            Col("order", "Pedido", "string"),
            Col("customer", "Cliente", "string"),
            Col("carrier", "Transportista", "string"),
            Col("attempt_number", "N.º de intento", "integer"),
            Col("attempted_at", "Fecha del intento", "datetime"),
            Col("failure_reason", "Motivo", "string"),
        ),
        _attempts_builder(failed=True),
        group="failure_reason",
    ),
    Report(
        "incidents",
        "Incidencias",
        "Incidencias creadas en el período. Fecha: creación.",
        "both",
        ("date_from", "date_to", "customer_id", "warehouse_id", "product_id", "status"),
        (
            Col("number", "Incidencia", "string"),
            Col("type", "Tipo", "string"),
            Col("customer", "Cliente", "string"),
            Col("warehouse_code", "Almacén", "string"),
            Col("title", "Título", "string"),
            Col("priority", "Prioridad", "string"),
            Col("status", "Estado", "string"),
            Col("occurred_at", "Ocurrió", "datetime"),
            Col("created_at", "Creada", "datetime"),
            Col("resolved_at", "Resuelta", "datetime"),
        ),
        _build_incidents,
        group="status",
    ),
    Report(
        "operational_times",
        "Tiempos operativos",
        "Por envío despachado: preparación, despacho y entrega con las horas entre hitos. "
        "Fecha: despacho. Solo uso interno.",
        "internal",
        (
            "date_from",
            "date_to",
            "customer_id",
            "warehouse_id",
            "status",
            "carrier_id",
            "operation_type",
        ),
        (
            Col("number", "Envío", "string"),
            Col("order", "Pedido", "string"),
            Col("customer", "Cliente", "string"),
            Col("carrier", "Transportista", "string"),
            Col("status", "Estado", "string"),
            Col("prepared_at", "Pedido preparado", "datetime"),
            Col("dispatched_at", "Despachado", "datetime"),
            Col("delivered_at", "Entregado", "datetime"),
            Col("prepared_to_dispatch_hours", "Horas preparación-despacho", "decimal"),
            Col("dispatch_to_delivery_hours", "Horas despacho-entrega", "decimal"),
        ),
        _build_operational_times,
        avgs=("prepared_to_dispatch_hours", "dispatch_to_delivery_hours"),
        group="status",
    ),
)
REPORTS_BY_CODE = {report.code: report for report in REPORTS}
assert all(set(r.filters) <= set(FILTER_NAMES) for r in REPORTS)  # noqa: S101 - catalog sanity


# --------------------------------------------------------------------------------------------- #
# Access and catalog listing
# --------------------------------------------------------------------------------------------- #
def _report_for(ctx: AuthContext, code: str) -> Report:
    report = REPORTS_BY_CODE.get(code)
    if report is None:
        raise NotFoundError("El reporte no existe.")
    if report.audience == "internal":
        require_internal(ctx, "Este reporte solo está disponible para usuarios internos.")
    return report


def _column_payload(col: Col) -> dict[str, str]:
    return {"key": col.key, "label": col.label, "type": col.type}


def list_reports(ctx: AuthContext) -> list[dict[str, Any]]:
    if ctx.is_carrier:
        raise ForbiddenError("Los usuarios de transportista no tienen acceso a los reportes.")
    return [
        {
            "code": report.code,
            "name": report.name,
            "description": report.description,
            "audience": report.audience,
            "filters": list(report.filters),
            "columns": [_column_payload(col) for col in report.columns],
        }
        for report in REPORTS
        if ctx.is_internal or report.audience == "both"
    ]


# --------------------------------------------------------------------------------------------- #
# Execution
# --------------------------------------------------------------------------------------------- #
def _json_value(value: Any, col_type: str) -> Any:
    if value is None:
        return None
    if col_type == "decimal":
        return format(Decimal(value), "f")
    if col_type == "integer":
        return int(value)
    if col_type in ("date", "datetime"):
        return value.isoformat()
    return str(value)


def _filters_info(report: Report, f: Filters) -> tuple[dict[str, str], list[str]]:
    applied: dict[str, str] = {}
    ignored: list[str] = []
    for name, value in f.provided().items():
        if name == "customer_id" or name in report.filters:
            applied[name] = serialize_filter(value)
        else:
            ignored.append(name)
    return applied, ignored


def _summary(report: Report, subquery: Any, total: int) -> dict[str, Any]:
    summary: dict[str, Any] = {"total_rows": total}
    if report.sums or report.avgs:
        exprs = [sa.func.sum(subquery.c[key]).label(key) for key in report.sums]
        exprs += [sa.func.avg(subquery.c[key]).label(f"avg_{key}") for key in report.avgs]
        row = db.session.execute(sa.select(*exprs).select_from(subquery)).mappings().one()
        types = {col.key: col.type for col in report.columns}
        for key in report.sums:
            total_value = Decimal(0 if row[key] is None else row[key])
            if types[key] == "decimal":
                total_value = total_value.quantize(Decimal("0.001"))
            summary[f"{key}_total"] = _json_value(total_value, types[key])
        for key in report.avgs:
            value = row[f"avg_{key}"]
            summary[f"{key}_avg"] = None if value is None else format(round(Decimal(value), 2), "f")
    if report.group:
        group_col = subquery.c[report.group]
        rows = db.session.execute(
            sa.select(group_col, sa.func.count()).select_from(subquery).group_by(group_col)
        ).all()
        summary[f"by_{report.group}"] = {
            (label if label is not None else "-"): int(count)
            for label, count in sorted(rows, key=lambda r: str(r[0]))
        }
    return summary


def run_report(ctx: AuthContext, code: str, args: dict[str, Any]) -> dict[str, Any]:
    report = _report_for(ctx, code)
    f = resolve_filters(ctx, args, READ)
    stmt = report.build(f)
    subquery = stmt.order_by(None).subquery("report")
    total = int(db.session.scalar(sa.select(sa.func.count()).select_from(subquery)) or 0)
    page, page_size = args["page"], args["page_size"]
    result = db.session.execute(stmt.limit(page_size).offset((page - 1) * page_size)).mappings()
    types = {col.key: col.type for col in report.columns}
    rows = [{key: _json_value(row[key], types[key]) for key in types} for row in result]
    applied, ignored = _filters_info(report, f)
    return {
        "code": report.code,
        "name": report.name,
        "columns": [_column_payload(col) for col in report.columns],
        "rows": rows,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, math.ceil(total / page_size)),
        "summary": _summary(report, subquery, total),
        "filters_applied": applied,
        "filters_ignored": sorted(ignored),
        "generated_at": datetime.now(UTC),
    }


@dataclass(frozen=True)
class ExportFile:
    content: bytes
    file_name: str
    content_type: str


def export_report(ctx: AuthContext, code: str, args: dict[str, Any], fmt: str) -> ExportFile:
    report = _report_for(ctx, code)
    f = resolve_filters(ctx, args, EXPORT)
    stmt = report.build(f)
    subquery = stmt.order_by(None).subquery("report")
    total = int(db.session.scalar(sa.select(sa.func.count()).select_from(subquery)) or 0)
    max_rows = int(current_app.config.get("EXPORT_MAX_ROWS", 50000))
    if total > max_rows:
        raise ValidationError(
            f"La exportación supera el máximo de {max_rows} filas. Acote los filtros.",
            code="export_too_large",
            details={"max_rows": max_rows, "total_rows": total},
        )
    keys = [col.key for col in report.columns]
    rows = [tuple(row[key] for key in keys) for row in db.session.execute(stmt).mappings()]
    if fmt == "xlsx":
        content = exporters.build_xlsx(report.name, report.columns, rows)
        content_type = exporters.XLSX_CONTENT_TYPE
    else:
        content = exporters.build_csv(report.columns, rows)
        content_type = exporters.CSV_CONTENT_TYPE

    applied, _ = _filters_info(report, f)
    record = ReportExport(
        user_id=ctx.user_id,
        customer_id=f.customer_id,
        report_code=report.code,
        format=fmt,
        filters=applied,
        row_count=len(rows),
    )
    db.session.add(record)
    db.session.commit()
    EventStore.record(
        EVENT_EXPORTED,
        actor_user_id=ctx.user_id,
        customer_id=f.customer_id,
        payload={
            "export_id": record.id,
            "report_code": report.code,
            "format": fmt,
            "row_count": len(rows),
            "filters": applied,
        },
    )
    return ExportFile(
        content=content,
        file_name=f"{report.code}_{date.today().isoformat()}.{fmt}",
        content_type=content_type,
    )
