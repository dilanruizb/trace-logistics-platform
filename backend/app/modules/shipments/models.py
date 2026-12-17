"""Shipments (ENV), packages (BUL), shipment items, tracking events and dispatches (DSP) (Etapa 6).

Ownership and integrity through composite FKs (same approach as Etapas 4 and 5):

- a shipment belongs to ONE order of the same customer and warehouse
  (``(order_id, customer_id, warehouse_id)``); its service must be a service of its carrier
  (``(carrier_service_id, carrier_id)``) and its dispatch must be of the same warehouse and carrier
  (``(dispatch_id, warehouse_id, carrier_id)``). ``dispatch_id`` is a single column, so a shipment
  is in at most one dispatch; a cancelled dispatch has no shipments (the service sets
  ``dispatch_id`` to NULL first, ``trg_dispatches_cancel_empty``);
- a package repeats ``customer_id`` (``(shipment_id, customer_id)``); an item points to its package
  ``(package_id, shipment_id)``, to its shipment ``(shipment_id, customer_id, order_id)`` and to an
  order line of THAT order with the same product ``(order_line_id, order_id, product_id)``;
  products to ``(product_id, customer_id)``; lots / serials to ``(lot_id, product_id)`` /
  ``(serial_id, product_id)``; lot / serial must match the product's tracking type
  (``trg_shipment_items_tracking``, same function as the inventory tables);
- tracking events repeat ``customer_id`` and are append-only
  (``trg_shipment_tracking_events_immutable``);
- dispatches group shipments of several customers, so they (and their documents) carry no
  ``customer_id``: ownership lives in each shipment.

Shipment status vs. dates / dispatch (``ck_shipments_status_dispatch_coherent`` and
``trg_shipments_dispatch_state``): PENDING and CANCELLED have no dispatch and no ``dispatched_at``;
READY may be in an OPEN dispatch; DISPATCHED and later have ``dispatched_at`` and a CONFIRMED
dispatch. Writers must confirm the dispatch row before moving its shipments to DISPATCHED.

``row_version`` is the ORM optimistic-lock counter; writers still lock rows with
``SELECT ... FOR UPDATE`` in the stable order order -> shipment -> dispatch -> balances.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models_base import (
    AuditUserMixin,
    CreatedAtMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)
from app.extensions import db

SHIPMENT_STATUSES = (
    "PENDING",
    "READY",
    "DISPATCHED",
    "IN_TRANSIT",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "FAILED_DELIVERY",
    "RETURNED",
    "CANCELLED",
)
# Statuses of a shipment that has physically left the warehouse.
SHIPMENT_DISPATCHED_STATUSES = (
    "DISPATCHED",
    "IN_TRANSIT",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "FAILED_DELIVERY",
    "RETURNED",
)
PACKAGE_TYPES = ("BOX", "PALLET", "ENVELOPE", "BAG", "OTHER")
TRACKING_EVENT_TYPES = ("STATUS_CHANGE", "NOTE", "EXTERNAL_UPDATE")
TRACKING_EVENT_SOURCES = ("MANUAL", "CARRIER_USER", "CARRIER_API", "SYSTEM")
DISPATCH_STATUSES = ("OPEN", "CONFIRMED", "CANCELLED")
DISPATCH_DOCUMENT_TYPES = ("REMITO", "GUIA", "MANIFIESTO", "OTRO")
DOCUMENT_CONTENT_TYPES = ("image/jpeg", "image/png", "image/webp", "application/pdf")
DOCUMENT_MAX_BYTES = 10 * 1024 * 1024
TRACKING_CODE_PATTERN = r"^TRC[A-Z0-9]{9}$"

QTY = sa.Numeric(18, 3)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def number_default(prefix: str, sequence: str) -> sa.TextClause:
    """Server default ``<prefix>000001`` from a sequence (text as PostgreSQL reflects it)."""
    return sa.text(f"trace_format_number('{prefix}'::text, nextval('{sequence}'::regclass))")


def _product_owner_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["product_id", "customer_id"],
        ["products.id", "products.customer_id"],
        name=f"fk_{table}_product_owner",
        ondelete="RESTRICT",
        onupdate="RESTRICT",
    )


def _lot_product_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["lot_id", "product_id"],
        ["product_lots.id", "product_lots.product_id"],
        name=f"fk_{table}_lot_product",
        ondelete="RESTRICT",
    )


def _serial_product_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["serial_id", "product_id"],
        ["product_serials.id", "product_serials.product_id"],
        name=f"fk_{table}_serial_product",
        ondelete="RESTRICT",
    )


def _view(target: str, cls_name: str, column: str, lazy: str = "selectin"):
    """Read-only many-to-one (the real constraint is a composite FK)."""
    return relationship(
        target,
        lazy=lazy,
        viewonly=True,
        primaryjoin=f"{cls_name}.{column} == {target}.id",
        foreign_keys=f"[{cls_name}.{column}]",
    )


class Shipment(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    """Unit that travels to a destination with a carrier (ENV-000001) and a tracking code."""

    __tablename__ = "shipments"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["order_id", "customer_id", "warehouse_id"],
            ["orders.id", "orders.customer_id", "orders.warehouse_id"],
            name="fk_shipments_order_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["carrier_service_id", "carrier_id"],
            ["carrier_services.id", "carrier_services.carrier_id"],
            name="fk_shipments_service_carrier",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["dispatch_id", "warehouse_id", "carrier_id"],
            ["dispatches.id", "dispatches.warehouse_id", "dispatches.carrier_id"],
            name="fk_shipments_dispatch_scope",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["returned_location_id", "warehouse_id"],
            ["locations.id", "locations.warehouse_id"],
            name="fk_shipments_returned_location_warehouse",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("id", "customer_id", name="uq_shipments_id_customer_id"),
        sa.UniqueConstraint("id", "customer_id", "order_id", name="uq_shipments_id_customer_order"),
        sa.Index("ix_shipments_customer_status", "customer_id", "status"),
        sa.Index("ix_shipments_status_created", "status", "created_at"),
        sa.Index("ix_shipments_customer_created", "customer_id", "created_at"),
        sa.Index("ix_shipments_carrier_status", "carrier_id", "status"),
        sa.Index("ix_shipments_warehouse_status", "warehouse_id", "status"),
        sa.CheckConstraint(
            f"tracking_code ~ '{TRACKING_CODE_PATTERN}'", name="tracking_code_format"
        ),
        sa.CheckConstraint(_in("status", SHIPMENT_STATUSES), name="status_valid"),
        sa.CheckConstraint(
            "destination IS NULL OR jsonb_typeof(destination) = 'object'",
            name="destination_is_object",
        ),
        sa.CheckConstraint("total_weight_kg >= 0", name="weight_not_negative"),
        sa.CheckConstraint("packages_count >= 0", name="packages_count_not_negative"),
        sa.CheckConstraint(
            "external_reference IS NULL OR length(trim(external_reference)) > 0",
            name="external_reference_not_blank",
        ),
        sa.CheckConstraint(
            "carrier_service_id IS NULL OR carrier_id IS NOT NULL", name="service_requires_carrier"
        ),
        sa.CheckConstraint(
            "dispatch_id IS NULL OR carrier_id IS NOT NULL", name="dispatch_requires_carrier"
        ),
        sa.CheckConstraint(
            "status NOT IN ('READY', "
            + ", ".join(repr(s) for s in SHIPMENT_DISPATCHED_STATUSES)
            + ") OR carrier_id IS NOT NULL",
            name="carrier_required_from_ready",
        ),
        sa.CheckConstraint(
            "(status IN ('PENDING', 'CANCELLED') "
            "AND dispatch_id IS NULL AND dispatched_at IS NULL) "
            "OR (status = 'READY' AND dispatched_at IS NULL) "
            f"OR ({_in('status', SHIPMENT_DISPATCHED_STATUSES)} "
            "AND dispatch_id IS NOT NULL AND dispatched_at IS NOT NULL)",
            name="status_dispatch_coherent",
        ),
        sa.CheckConstraint(
            "(status = 'CANCELLED') = (cancelled_at IS NOT NULL) "
            "AND (status <> 'CANCELLED' OR cancelled_reason IS NOT NULL) "
            "AND (status = 'CANCELLED' OR cancelled_reason IS NULL)",
            name="cancelled_coherent",
        ),
        sa.CheckConstraint(
            "(status = 'RETURNED') = (returned_at IS NOT NULL) "
            "AND (returned_at IS NULL) = (returned_reason IS NULL) "
            "AND (returned_at IS NULL) = (returned_location_id IS NULL)",
            name="returned_coherent",
        ),
    )

    number: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        unique=True,
        server_default=number_default("ENV-", "shipment_number_seq"),
    )
    tracking_code: Mapped[str] = mapped_column(sa.String(12), nullable=False, unique=True)
    external_reference: Mapped[str | None] = mapped_column(sa.String(100), nullable=True)
    order_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    warehouse_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("warehouses.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    carrier_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("carriers.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    carrier_service_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, index=True)
    status: Mapped[str] = mapped_column(
        sa.String(20), nullable=False, default="PENDING", server_default="PENDING"
    )
    destination: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    dispatch_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, index=True)
    dispatched_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    total_weight_kg: Mapped[Decimal] = mapped_column(
        sa.Numeric(12, 3), nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )
    packages_count: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, default=0, server_default=sa.text("0")
    )
    notes: Mapped[str | None] = mapped_column(sa.String(1000), nullable=True)
    cancelled_reason: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    returned_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    returned_reason: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    returned_location_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True)
    row_version: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("1")
    )

    __mapper_args__ = {"version_id_col": row_version}  # noqa: RUF012

    customer = relationship("Customer", lazy="selectin")
    warehouse = relationship("Warehouse", lazy="selectin")
    carrier = relationship("Carrier", lazy="selectin")
    # Heavy graph (lines, picking...): loaded on demand to avoid Order <-> Shipment loops.
    order = _view("Order", "Shipment", "order_id", lazy="select")
    carrier_service = _view("CarrierService", "Shipment", "carrier_service_id")
    dispatch = _view("Dispatch", "Shipment", "dispatch_id")
    returned_location = _view("Location", "Shipment", "returned_location_id", lazy="select")
    packages: Mapped[list[ShipmentPackage]] = relationship(
        back_populates="shipment",
        lazy="selectin",
        cascade="all, delete-orphan",
        order_by="ShipmentPackage.created_at, ShipmentPackage.id",
        foreign_keys="ShipmentPackage.shipment_id",
        primaryjoin="Shipment.id == ShipmentPackage.shipment_id",
    )
    tracking_events: Mapped[list[ShipmentTrackingEvent]] = relationship(
        lazy="select",
        viewonly=True,
        order_by="ShipmentTrackingEvent.occurred_at, ShipmentTrackingEvent.created_at, "
        "ShipmentTrackingEvent.id",
        foreign_keys="ShipmentTrackingEvent.shipment_id",
        primaryjoin="Shipment.id == ShipmentTrackingEvent.shipment_id",
    )


class ShipmentPackage(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    """Package (BUL-000001) of a shipment. Removed only while the shipment is PENDING."""

    __tablename__ = "shipment_packages"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["shipment_id", "customer_id"],
            ["shipments.id", "shipments.customer_id"],
            name="fk_shipment_packages_shipment_owner",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("id", "shipment_id", name="uq_shipment_packages_id_shipment_id"),
        sa.CheckConstraint(_in("package_type", PACKAGE_TYPES), name="package_type_valid"),
        sa.CheckConstraint("weight_kg > 0", name="weight_positive"),
        sa.CheckConstraint("length_cm IS NULL OR length_cm > 0", name="length_positive"),
        sa.CheckConstraint("width_cm IS NULL OR width_cm > 0", name="width_positive"),
        sa.CheckConstraint("height_cm IS NULL OR height_cm > 0", name="height_positive"),
        sa.CheckConstraint(
            "volume_m3 IS NULL OR (volume_m3 > 0 AND length_cm IS NOT NULL "
            "AND width_cm IS NOT NULL AND height_cm IS NOT NULL)",
            name="volume_coherent",
        ),
        sa.CheckConstraint("label IS NULL OR length(trim(label)) > 0", name="label_not_blank"),
    )

    number: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        unique=True,
        server_default=number_default("BUL-", "package_number_seq"),
    )
    shipment_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    package_type: Mapped[str] = mapped_column(
        sa.String(10), nullable=False, default="BOX", server_default="BOX"
    )
    weight_kg: Mapped[Decimal] = mapped_column(sa.Numeric(10, 3), nullable=False)
    length_cm: Mapped[Decimal | None] = mapped_column(sa.Numeric(8, 2), nullable=True)
    width_cm: Mapped[Decimal | None] = mapped_column(sa.Numeric(8, 2), nullable=True)
    height_cm: Mapped[Decimal | None] = mapped_column(sa.Numeric(8, 2), nullable=True)
    volume_m3: Mapped[Decimal | None] = mapped_column(sa.Numeric(12, 6), nullable=True)
    label: Mapped[str | None] = mapped_column(sa.String(100), nullable=True)
    row_version: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("1")
    )

    __mapper_args__ = {"version_id_col": row_version}  # noqa: RUF012

    shipment: Mapped[Shipment] = relationship(
        back_populates="packages",
        foreign_keys=[shipment_id],
        primaryjoin="Shipment.id == ShipmentPackage.shipment_id",
    )
    items: Mapped[list[ShipmentItem]] = relationship(
        back_populates="package",
        lazy="selectin",
        cascade="all, delete-orphan",
        order_by="ShipmentItem.created_at, ShipmentItem.id",
        foreign_keys="ShipmentItem.package_id",
        primaryjoin="ShipmentPackage.id == ShipmentItem.package_id",
    )


class ShipmentItem(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    """Quantity of an order line (with lot / serial) inside a package. Replaced with the package.

    ``shipment_id`` and ``order_id`` are repeated on purpose: they let the composite FKs prove that
    the package, the shipment and the order line belong together. A serial can be in only one
    package of a shipment (``uq_shipment_items_shipment_serial``).
    """

    __tablename__ = "shipment_items"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["package_id", "shipment_id"],
            ["shipment_packages.id", "shipment_packages.shipment_id"],
            name="fk_shipment_items_package_shipment",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["shipment_id", "customer_id", "order_id"],
            ["shipments.id", "shipments.customer_id", "shipments.order_id"],
            name="fk_shipment_items_shipment_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["order_line_id", "order_id", "product_id"],
            ["order_lines.id", "order_lines.order_id", "order_lines.product_id"],
            name="fk_shipment_items_order_line_product",
            ondelete="RESTRICT",
        ),
        _product_owner_fk("shipment_items"),
        _lot_product_fk("shipment_items"),
        _serial_product_fk("shipment_items"),
        sa.Index(
            "uq_shipment_items_package_line_lot_serial",
            "package_id",
            "order_line_id",
            "lot_id",
            "serial_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
        sa.Index(
            "uq_shipment_items_shipment_serial",
            "shipment_id",
            "serial_id",
            unique=True,
            postgresql_where=sa.text("serial_id IS NOT NULL"),
        ),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
        sa.CheckConstraint("serial_id IS NULL OR quantity = 1", name="serial_single_unit"),
        sa.UniqueConstraint("id", "customer_id", name="uq_shipment_items_id_customer_id"),
        sa.CheckConstraint("delivered_quantity >= 0", name="delivered_not_negative"),
        sa.CheckConstraint("returned_quantity >= 0", name="returned_not_negative"),
        sa.CheckConstraint(
            "delivered_quantity + returned_quantity <= quantity", name="delivery_within_quantity"
        ),
    )

    package_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    shipment_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    order_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    order_line_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    product_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    lot_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, index=True)
    serial_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, index=True)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    # Etapa 7: only grow (``trg_shipment_items_delivery_monotonic``); pending = quantity - both.
    delivered_quantity: Mapped[Decimal] = mapped_column(
        QTY, nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )
    returned_quantity: Mapped[Decimal] = mapped_column(
        QTY, nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )

    package: Mapped[ShipmentPackage] = relationship(
        back_populates="items",
        foreign_keys=[package_id],
        primaryjoin="ShipmentPackage.id == ShipmentItem.package_id",
    )
    product = _view("Product", "ShipmentItem", "product_id")
    lot = _view("Lot", "ShipmentItem", "lot_id")
    serial = _view("Serial", "ShipmentItem", "serial_id")
    order_line = _view("OrderLine", "ShipmentItem", "order_line_id", lazy="select")


class ShipmentTrackingEvent(UUIDPrimaryKeyMixin, CreatedAtMixin, db.Model):
    """Tracking history entry of a shipment. Append-only.

    ``status`` is the resulting status of the shipment. ``location_text`` is declared by whoever
    reports the event (never verified). ``external_event_id`` makes the carrier webhook idempotent
    (``uq_shipment_tracking_events_shipment_external``; NULLs are distinct).
    """

    __tablename__ = "shipment_tracking_events"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["shipment_id", "customer_id"],
            ["shipments.id", "shipments.customer_id"],
            name="fk_shipment_tracking_events_shipment_owner",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "shipment_id",
            "external_event_id",
            name="uq_shipment_tracking_events_shipment_external",
        ),
        sa.Index("ix_shipment_tracking_events_shipment_occurred", "shipment_id", "occurred_at"),
        sa.CheckConstraint(_in("status", SHIPMENT_STATUSES), name="status_valid"),
        sa.CheckConstraint(_in("event_type", TRACKING_EVENT_TYPES), name="event_type_valid"),
        sa.CheckConstraint(_in("source", TRACKING_EVENT_SOURCES), name="source_valid"),
        sa.CheckConstraint(
            "external_event_id IS NULL OR "
            "(source = 'CARRIER_API' AND length(trim(external_event_id)) > 0)",
            name="external_requires_api",
        ),
        sa.CheckConstraint(
            "source NOT IN ('MANUAL', 'CARRIER_USER') OR recorded_by_id IS NOT NULL",
            name="recorded_by_required",
        ),
    )

    shipment_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(sa.String(20), nullable=False)
    event_type: Mapped[str] = mapped_column(
        sa.String(15), nullable=False, default="STATUS_CHANGE", server_default="STATUS_CHANGE"
    )
    occurred_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    location_text: Mapped[str | None] = mapped_column(sa.String(200), nullable=True)
    notes: Mapped[str | None] = mapped_column(sa.String(1000), nullable=True)
    source: Mapped[str] = mapped_column(
        sa.String(12), nullable=False, default="SYSTEM", server_default="SYSTEM"
    )
    # RESTRICT (not SET NULL): the row is immutable and NULL means "the system / the carrier API".
    recorded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    external_event_id: Mapped[str | None] = mapped_column(sa.String(100), nullable=True)

    recorded_by = relationship("User", foreign_keys=[recorded_by_id], lazy="selectin")


class Dispatch(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    """Physical departure (DSP-000001) of READY shipments of one warehouse and one carrier.

    OPEN -> CONFIRMED | CANCELLED (final states; ``trg_dispatches_status_transition``).
    ``responsible_id`` is the operator that confirmed it (NULL while OPEN / CANCELLED).
    """

    __tablename__ = "dispatches"
    __table_args__ = (
        sa.UniqueConstraint(
            "id", "warehouse_id", "carrier_id", name="uq_dispatches_id_warehouse_carrier"
        ),
        sa.Index("ix_dispatches_warehouse_status", "warehouse_id", "status"),
        sa.Index("ix_dispatches_carrier_status", "carrier_id", "status"),
        sa.Index("ix_dispatches_status_created", "status", "created_at"),
        sa.CheckConstraint(_in("status", DISPATCH_STATUSES), name="status_valid"),
        sa.CheckConstraint(
            "(status = 'CONFIRMED') = (dispatched_at IS NOT NULL) "
            "AND (status = 'CONFIRMED') = (responsible_id IS NOT NULL)",
            name="confirmed_coherent",
        ),
        sa.CheckConstraint(
            "(status = 'CANCELLED') = (cancelled_at IS NOT NULL) "
            "AND (status <> 'CANCELLED' OR cancelled_reason IS NOT NULL) "
            "AND (status = 'CANCELLED' OR cancelled_reason IS NULL)",
            name="cancelled_coherent",
        ),
        sa.CheckConstraint(
            "vehicle_plate IS NULL OR length(trim(vehicle_plate)) > 0",
            name="vehicle_plate_not_blank",
        ),
        sa.CheckConstraint(
            "driver_name IS NULL OR length(trim(driver_name)) > 0", name="driver_name_not_blank"
        ),
    )

    number: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        unique=True,
        server_default=number_default("DSP-", "dispatch_number_seq"),
    )
    warehouse_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("warehouses.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    carrier_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("carriers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        sa.String(10), nullable=False, default="OPEN", server_default="OPEN"
    )
    scheduled_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    dispatched_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    responsible_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    vehicle_plate: Mapped[str | None] = mapped_column(sa.String(20), nullable=True)
    driver_name: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(sa.String(1000), nullable=True)
    cancelled_reason: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    row_version: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("1")
    )

    __mapper_args__ = {"version_id_col": row_version}  # noqa: RUF012

    warehouse = relationship("Warehouse", lazy="selectin")
    carrier = relationship("Carrier", lazy="selectin")
    responsible = relationship("User", foreign_keys=[responsible_id], lazy="selectin")
    # Writers set ``Shipment.dispatch_id`` directly (composite FK): this is a read-only view.
    shipments: Mapped[list[Shipment]] = relationship(
        lazy="selectin",
        viewonly=True,
        order_by="Shipment.created_at, Shipment.id",
        foreign_keys="Shipment.dispatch_id",
        primaryjoin="Dispatch.id == Shipment.dispatch_id",
    )
    documents: Mapped[list[DispatchDocument]] = relationship(
        back_populates="dispatch",
        lazy="selectin",
        order_by="DispatchDocument.uploaded_at, DispatchDocument.id",
    )


class DispatchDocument(UUIDPrimaryKeyMixin, db.Model):
    """File attached to a dispatch (remito, guide, manifest). Never deleted."""

    __tablename__ = "dispatch_documents"
    __table_args__ = (
        sa.CheckConstraint(
            _in("document_type", DISPATCH_DOCUMENT_TYPES), name="document_type_valid"
        ),
        sa.CheckConstraint("length(trim(file_name)) > 0", name="file_name_not_blank"),
        sa.CheckConstraint(_in("content_type", DOCUMENT_CONTENT_TYPES), name="content_type_valid"),
        sa.CheckConstraint(
            f"size_bytes > 0 AND size_bytes <= {DOCUMENT_MAX_BYTES}", name="size_valid"
        ),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
    )

    dispatch_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("dispatches.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    document_type: Mapped[str] = mapped_column(
        sa.String(12), nullable=False, default="OTRO", server_default="OTRO"
    )
    file_name: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    stored_name: Mapped[str] = mapped_column(sa.String(255), nullable=False, unique=True)
    content_type: Mapped[str] = mapped_column(sa.String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(sa.BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(sa.CHAR(64), nullable=False)
    description: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    uploaded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    dispatch: Mapped[Dispatch] = relationship(back_populates="documents")
    uploaded_by = relationship("User", foreign_keys=[uploaded_by_id], lazy="selectin")
