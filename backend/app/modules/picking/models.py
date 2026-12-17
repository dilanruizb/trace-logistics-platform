"""Picking orders (PICK), picking lines and picking differences (DPK) (Etapa 5).

Integrity through composite FKs:

- a picking order belongs to an order of the same customer and warehouse
  (``(order_id, customer_id, warehouse_id)``) and its staging location is in that warehouse
  (``(staging_location_id, warehouse_id)``);
- a picking line repeats ``customer_id`` and ``order_id`` of its picking order
  (``(picking_order_id, customer_id, order_id)``) and its order line must be a line of that same
  order with the same product (``(order_line_id, order_id, product_id)``);
- a picking difference points to its line with ``(picking_line_id, picking_order_id, product_id)``
  and to the picking order with ``(picking_order_id, customer_id, order_id)``.

A reservation allocation can be in at most one PENDING picking line
(``uq_picking_lines_allocation_pending``). ``reservation_allocation_id`` is ``ON DELETE SET NULL``
because allocations may be merged / removed when picked stock moves to the dispatch location.

Lot / serial must match the tracking type of the product (``trg_picking_lines_tracking``,
``trg_picking_differences_tracking``, same function as the inventory tables).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models_base import (
    AuditUserMixin,
    CreatedAtMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)
from app.extensions import db

PICKING_ORDER_STATUSES = ("PENDING", "IN_PROGRESS", "COMPLETED", "CANCELLED")
PICKING_LINE_STATUSES = ("PENDING", "PICKED", "SHORT", "PARTIAL", "CANCELLED")
PICKING_CONFIRMED_LINE_STATUSES = ("PICKED", "SHORT", "PARTIAL")
PICKING_DIFFERENCE_REASONS = ("NOT_FOUND", "DAMAGED", "WRONG_QUANTITY", "OTHER")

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


def _view(target: str, cls_name: str, column: str):
    """Read-only many-to-one (the real constraint is a composite FK)."""
    return relationship(
        target,
        lazy="selectin",
        viewonly=True,
        primaryjoin=f"{cls_name}.{column} == {target}.id",
        foreign_keys=f"[{cls_name}.{column}]",
    )


class PickingOrder(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    """Preparation of (part of) an order: picks reserved stock and moves it to ``staging``."""

    __tablename__ = "picking_orders"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["order_id", "customer_id", "warehouse_id"],
            ["orders.id", "orders.customer_id", "orders.warehouse_id"],
            name="fk_picking_orders_order_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["staging_location_id", "warehouse_id"],
            ["locations.id", "locations.warehouse_id"],
            name="fk_picking_orders_staging_location_warehouse",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "id", "customer_id", "order_id", name="uq_picking_orders_id_customer_order"
        ),
        # Target of the ownership FK of incidents (Etapa 8).
        sa.UniqueConstraint("id", "customer_id", name="uq_picking_orders_id_customer_id"),
        sa.Index("ix_picking_orders_customer_status", "customer_id", "status"),
        sa.Index("ix_picking_orders_warehouse_status", "warehouse_id", "status"),
        sa.Index("ix_picking_orders_assigned_status", "assigned_to_id", "status"),
        sa.CheckConstraint(_in("status", PICKING_ORDER_STATUSES), name="status_valid"),
        sa.CheckConstraint(
            "(status <> 'PENDING' OR started_at IS NULL) "
            "AND (status NOT IN ('IN_PROGRESS', 'COMPLETED') OR started_at IS NOT NULL)",
            name="started_coherent",
        ),
        sa.CheckConstraint(
            "(status = 'COMPLETED') = (completed_at IS NOT NULL)", name="completed_coherent"
        ),
        sa.CheckConstraint(
            "(status = 'CANCELLED') = (cancelled_at IS NOT NULL) "
            "AND (status = 'CANCELLED') = (cancelled_reason IS NOT NULL)",
            name="cancelled_coherent",
        ),
    )

    number: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        unique=True,
        server_default=number_default("PICK-", "picking_order_number_seq"),
    )
    order_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    warehouse_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("warehouses.id", ondelete="RESTRICT"), nullable=False
    )
    staging_location_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        sa.String(12), nullable=False, default="PENDING", server_default="PENDING"
    )
    assigned_to_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    cancelled_reason: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    row_version: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("1")
    )

    __mapper_args__ = {"version_id_col": row_version}  # noqa: RUF012

    customer = relationship("Customer", lazy="selectin")
    warehouse = relationship("Warehouse", lazy="selectin")
    order = _view("Order", "PickingOrder", "order_id")
    staging_location = _view("Location", "PickingOrder", "staging_location_id")
    assigned_to = relationship("User", foreign_keys=[assigned_to_id], lazy="selectin")
    lines: Mapped[list[PickingLine]] = relationship(
        back_populates="picking_order",
        lazy="selectin",
        order_by="PickingLine.sequence, PickingLine.id",
        foreign_keys="PickingLine.picking_order_id",
        primaryjoin="PickingOrder.id == PickingLine.picking_order_id",
    )


class PickingLine(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    """One reservation allocation to pick (suggested location / lot / serial).

    Status vs. quantities: PENDING / CANCELLED -> nothing picked or short; PICKED -> all picked;
    SHORT -> nothing picked, all short; PARTIAL -> both. A short quantity requires a reason.
    """

    __tablename__ = "picking_lines"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["picking_order_id", "customer_id", "order_id"],
            ["picking_orders.id", "picking_orders.customer_id", "picking_orders.order_id"],
            name="fk_picking_lines_picking_order_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["order_line_id", "order_id", "product_id"],
            ["order_lines.id", "order_lines.order_id", "order_lines.product_id"],
            name="fk_picking_lines_order_line_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reservation_allocation_id"],
            ["inventory_reservation_allocations.id"],
            name="fk_picking_lines_reservation_allocation",
            ondelete="SET NULL",
        ),
        _product_owner_fk("picking_lines"),
        _lot_product_fk("picking_lines"),
        _serial_product_fk("picking_lines"),
        sa.UniqueConstraint(
            "id", "picking_order_id", "product_id", name="uq_picking_lines_id_picking_product"
        ),
        sa.UniqueConstraint(
            "picking_order_id", "sequence", name="uq_picking_lines_picking_sequence"
        ),
        sa.Index(
            "uq_picking_lines_allocation_pending",
            "reservation_allocation_id",
            unique=True,
            postgresql_where=sa.text(
                "status = 'PENDING' AND reservation_allocation_id IS NOT NULL"
            ),
        ),
        sa.CheckConstraint(_in("status", PICKING_LINE_STATUSES), name="status_valid"),
        sa.CheckConstraint("quantity_to_pick > 0", name="to_pick_positive"),
        sa.CheckConstraint("picked_quantity >= 0", name="picked_not_negative"),
        sa.CheckConstraint("short_quantity >= 0", name="short_not_negative"),
        sa.CheckConstraint(
            "picked_quantity + short_quantity <= quantity_to_pick",
            name="picked_short_within_to_pick",
        ),
        sa.CheckConstraint(
            "(status IN ('PENDING', 'CANCELLED') AND picked_quantity = 0 AND short_quantity = 0)"
            " OR (status = 'PICKED' AND picked_quantity = quantity_to_pick"
            " AND short_quantity = 0)"
            " OR (status = 'SHORT' AND picked_quantity = 0 AND short_quantity = quantity_to_pick)"
            " OR (status = 'PARTIAL' AND picked_quantity > 0 AND short_quantity > 0"
            " AND picked_quantity + short_quantity = quantity_to_pick)",
            name="status_matches_quantities",
        ),
        sa.CheckConstraint(
            "difference_reason IS NULL OR " + _in("difference_reason", PICKING_DIFFERENCE_REASONS),
            name="difference_reason_valid",
        ),
        sa.CheckConstraint(
            "(short_quantity > 0) = (difference_reason IS NOT NULL)",
            name="difference_reason_required",
        ),
        sa.CheckConstraint(
            "(status IN ('PICKED', 'SHORT', 'PARTIAL')) = (picked_at IS NOT NULL)",
            name="picked_at_coherent",
        ),
        sa.CheckConstraint("serial_id IS NULL OR quantity_to_pick = 1", name="serial_single_unit"),
        sa.CheckConstraint("sequence >= 1", name="sequence_positive"),
    )

    picking_order_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    order_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    order_line_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    product_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    lot_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, index=True)
    serial_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, index=True)
    reservation_allocation_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True)
    from_location_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("locations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    quantity_to_pick: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    picked_quantity: Mapped[Decimal] = mapped_column(
        QTY, nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )
    short_quantity: Mapped[Decimal] = mapped_column(
        QTY, nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )
    status: Mapped[str] = mapped_column(
        sa.String(10), nullable=False, default="PENDING", server_default="PENDING"
    )
    difference_reason: Mapped[str | None] = mapped_column(sa.String(20), nullable=True)
    difference_notes: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    picked_by_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    picked_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    sequence: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    row_version: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("1")
    )

    __mapper_args__ = {"version_id_col": row_version}  # noqa: RUF012

    picking_order: Mapped[PickingOrder] = relationship(
        back_populates="lines",
        foreign_keys=[picking_order_id],
        primaryjoin="PickingOrder.id == PickingLine.picking_order_id",
    )
    order_line = _view("OrderLine", "PickingLine", "order_line_id")
    product = _view("Product", "PickingLine", "product_id")
    lot = _view("Lot", "PickingLine", "lot_id")
    serial = _view("Serial", "PickingLine", "serial_id")
    reservation_allocation = _view(
        "InventoryReservationAllocation", "PickingLine", "reservation_allocation_id"
    )
    from_location = relationship("Location", foreign_keys=[from_location_id], lazy="selectin")
    picked_by = relationship("User", foreign_keys=[picked_by_id], lazy="selectin")


class PickingDifference(UUIDPrimaryKeyMixin, CreatedAtMixin, db.Model):
    """Shortfall reported while picking a line (the missing stock was BLOCKED at the origin)."""

    __tablename__ = "picking_differences"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["picking_line_id", "picking_order_id", "product_id"],
            ["picking_lines.id", "picking_lines.picking_order_id", "picking_lines.product_id"],
            name="fk_picking_differences_picking_line",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["picking_order_id", "customer_id", "order_id"],
            ["picking_orders.id", "picking_orders.customer_id", "picking_orders.order_id"],
            name="fk_picking_differences_picking_order_owner",
            ondelete="RESTRICT",
        ),
        _product_owner_fk("picking_differences"),
        _lot_product_fk("picking_differences"),
        _serial_product_fk("picking_differences"),
        sa.Index("ix_picking_differences_customer_reviewed", "customer_id", "reviewed"),
        sa.CheckConstraint(_in("reason", PICKING_DIFFERENCE_REASONS), name="reason_valid"),
        sa.CheckConstraint("expected_quantity > 0", name="expected_positive"),
        sa.CheckConstraint("picked_quantity >= 0", name="picked_not_negative"),
        sa.CheckConstraint("missing_quantity > 0", name="missing_positive"),
        sa.CheckConstraint(
            "picked_quantity + missing_quantity = expected_quantity",
            name="quantities_add_up",
        ),
        sa.CheckConstraint(
            "reviewed = (reviewed_at IS NOT NULL) AND reviewed = (review_notes IS NOT NULL)",
            name="review_coherent",
        ),
        sa.CheckConstraint("serial_id IS NULL OR expected_quantity = 1", name="serial_single_unit"),
    )

    number: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        unique=True,
        server_default=number_default("DPK-", "picking_difference_number_seq"),
    )
    picking_line_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, unique=True)
    picking_order_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    order_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    lot_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True)
    serial_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True)
    location_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("locations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    expected_quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    picked_quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    missing_quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    reason: Mapped[str] = mapped_column(sa.String(20), nullable=False)
    notes: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    reported_by_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reported_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    reviewed: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=False, server_default=sa.text("false")
    )
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    review_notes: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)

    customer = relationship("Customer", lazy="selectin")
    picking_order = _view("PickingOrder", "PickingDifference", "picking_order_id")
    picking_line = _view("PickingLine", "PickingDifference", "picking_line_id")
    order = _view("Order", "PickingDifference", "order_id")
    product = _view("Product", "PickingDifference", "product_id")
    lot = _view("Lot", "PickingDifference", "lot_id")
    serial = _view("Serial", "PickingDifference", "serial_id")
    location = relationship("Location", foreign_keys=[location_id], lazy="selectin")
    reported_by = relationship("User", foreign_keys=[reported_by_id], lazy="selectin")
    reviewed_by = relationship("User", foreign_keys=[reviewed_by_id], lazy="selectin")
