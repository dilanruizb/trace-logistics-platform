"""Inventory: balances, immutable movements, inter-warehouse transfers and reservations (Etapa 4).

- ``inventory_balances``: one row per customer + product + location + lot + serial + status
  (unique with ``NULLS NOT DISTINCT``). ``CHECK`` constraints forbid negative stock, reserved above
  the quantity, reserved outside AVAILABLE and serials with more than one unit; a partial unique
  index keeps each serial with stock in a single row. Rows are never deleted (zero rows stay, they
  are referenced by reservation allocations).
- ``inventory_movements``: append-only. A trigger rejects every UPDATE/DELETE; corrections are
  REVERSAL movements (at most one per movement, partial unique index).
- Product references use ``ON UPDATE RESTRICT``: a product with stock or history keeps its owner.

Document numbers come from PostgreSQL sequences (``MOV-``, ``TRF-``, ``RES-``).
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

STOCK_STATUSES = ("AVAILABLE", "BLOCKED", "INSPECTION", "IN_TRANSIT")
MOVEMENT_TYPES = (
    "RECEIPT",
    "ISSUE",
    "ADJUSTMENT",
    "RELOCATION",
    "STATUS_CHANGE",
    "TRANSFER_OUT",
    "TRANSFER_IN",
    "REVERSAL",
    "SHIPMENT_OUT",  # Etapa 6: dispatch confirmation (from side only)
    "RETURN_IN",  # Etapa 6: returned shipment into a RETURNS location (to side only)
)
TRANSFER_STATUSES = ("IN_TRANSIT", "RECEIVED", "CANCELLED")
RESERVATION_STATUSES = ("ACTIVE", "RELEASED", "CONSUMED")
RESERVATION_REFERENCE_TYPE_PATTERN = r"^[a-z_]{2,30}$"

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


class InventoryBalance(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    """Stock of a customer's product at a location, by lot, serial and status.

    ``version`` is the ORM version counter (``version_id_col``): every ORM UPDATE checks and bumps
    it. Writers must still lock the rows with ``SELECT ... FOR UPDATE`` in a stable order.
    """

    __tablename__ = "inventory_balances"
    __table_args__ = (
        _product_owner_fk("inventory_balances"),
        _lot_product_fk("inventory_balances"),
        _serial_product_fk("inventory_balances"),
        sa.ForeignKeyConstraint(
            ["location_id", "warehouse_id"],
            ["locations.id", "locations.warehouse_id"],
            name="fk_inventory_balances_location_warehouse",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("id", "customer_id", name="uq_inventory_balances_id_customer_id"),
        sa.Index(
            "uq_inventory_balances_key",
            "customer_id",
            "product_id",
            "location_id",
            "lot_id",
            "serial_id",
            "stock_status",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
        sa.Index(
            "uq_inventory_balances_serial_in_stock",
            "serial_id",
            unique=True,
            postgresql_where=sa.text("serial_id IS NOT NULL AND quantity > 0"),
        ),
        sa.Index(
            "ix_inventory_balances_customer_product_warehouse",
            "customer_id",
            "product_id",
            "warehouse_id",
        ),
        sa.Index("ix_inventory_balances_warehouse_product", "warehouse_id", "product_id"),
        sa.CheckConstraint(_in("stock_status", STOCK_STATUSES), name="stock_status_valid"),
        sa.CheckConstraint("quantity >= 0", name="quantity_not_negative"),
        sa.CheckConstraint("reserved_quantity >= 0", name="reserved_not_negative"),
        sa.CheckConstraint("reserved_quantity <= quantity", name="reserved_within_quantity"),
        sa.CheckConstraint(
            "reserved_quantity = 0 OR stock_status = 'AVAILABLE'", name="reserved_only_available"
        ),
        sa.CheckConstraint("serial_id IS NULL OR quantity <= 1", name="serial_single_unit"),
    )

    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    warehouse_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("warehouses.id", ondelete="RESTRICT"), nullable=False
    )
    location_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    lot_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, index=True)
    serial_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True)
    stock_status: Mapped[str] = mapped_column(sa.String(12), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(
        QTY, nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )
    reserved_quantity: Mapped[Decimal] = mapped_column(
        QTY, nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )
    version: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default=sa.text("1"))

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012

    customer = relationship("Customer", lazy="selectin")
    warehouse = relationship("Warehouse", lazy="selectin")
    product = _view("Product", "InventoryBalance", "product_id")
    location = _view("Location", "InventoryBalance", "location_id")
    lot = _view("Lot", "InventoryBalance", "lot_id")
    serial = _view("Serial", "InventoryBalance", "serial_id")


class InventoryMovement(UUIDPrimaryKeyMixin, CreatedAtMixin, db.Model):
    """Confirmed stock movement. Append-only: PostgreSQL rejects UPDATE and DELETE."""

    __tablename__ = "inventory_movements"
    __table_args__ = (
        _product_owner_fk("inventory_movements"),
        _lot_product_fk("inventory_movements"),
        _serial_product_fk("inventory_movements"),
        sa.Index(
            "uq_inventory_movements_single_reversal",
            "reverses_movement_id",
            unique=True,
            postgresql_where=sa.text("reverses_movement_id IS NOT NULL"),
        ),
        sa.Index("ix_inventory_movements_customer_created", "customer_id", "created_at"),
        sa.Index(
            "ix_inventory_movements_customer_product_created",
            "customer_id",
            "product_id",
            "created_at",
        ),
        sa.Index("ix_inventory_movements_product_created", "product_id", "created_at"),
        sa.Index("ix_inventory_movements_reference", "reference_type", "reference_id"),
        sa.CheckConstraint(_in("movement_type", MOVEMENT_TYPES), name="movement_type_valid"),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
        sa.CheckConstraint(
            "from_location_id IS NOT NULL OR to_location_id IS NOT NULL", name="has_side"
        ),
        sa.CheckConstraint(
            "(from_location_id IS NULL) = (from_status IS NULL)", name="from_side_complete"
        ),
        sa.CheckConstraint(
            "(to_location_id IS NULL) = (to_status IS NULL)", name="to_side_complete"
        ),
        sa.CheckConstraint(
            "from_status IS NULL OR " + _in("from_status", STOCK_STATUSES),
            name="from_status_valid",
        ),
        sa.CheckConstraint(
            "to_status IS NULL OR " + _in("to_status", STOCK_STATUSES), name="to_status_valid"
        ),
        sa.CheckConstraint(
            "(movement_type = 'REVERSAL') = (reverses_movement_id IS NOT NULL)",
            name="reversal_reference",
        ),
        sa.CheckConstraint("serial_id IS NULL OR quantity = 1", name="serial_single_unit"),
        sa.CheckConstraint(
            "movement_type NOT IN ('SHIPMENT_OUT', 'RETURN_IN') "
            "OR (movement_type = 'SHIPMENT_OUT' "
            "AND from_location_id IS NOT NULL AND to_location_id IS NULL) "
            "OR (movement_type = 'RETURN_IN' "
            "AND to_location_id IS NOT NULL AND from_location_id IS NULL)",
            name="shipment_sides",
        ),
    )

    number: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        unique=True,
        server_default=number_default("MOV-", "inventory_movement_number_seq"),
    )
    movement_type: Mapped[str] = mapped_column(sa.String(15), nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
    lot_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, index=True)
    serial_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, index=True)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    from_location_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("locations.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    from_status: Mapped[str | None] = mapped_column(sa.String(12), nullable=True)
    to_location_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("locations.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    to_status: Mapped[str | None] = mapped_column(sa.String(12), nullable=True)
    reason: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    reference_type: Mapped[str | None] = mapped_column(sa.String(30), nullable=True)
    reference_id: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    reference_number: Mapped[str | None] = mapped_column(sa.String(30), nullable=True)
    reverses_movement_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("inventory_movements.id", ondelete="RESTRICT"), nullable=True
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True, sort_order=102
    )

    customer = relationship("Customer", lazy="selectin")
    product = _view("Product", "InventoryMovement", "product_id")
    lot = _view("Lot", "InventoryMovement", "lot_id")
    serial = _view("Serial", "InventoryMovement", "serial_id")
    from_location = relationship("Location", foreign_keys=[from_location_id], lazy="selectin")
    to_location = relationship("Location", foreign_keys=[to_location_id], lazy="selectin")
    created_by = relationship("User", foreign_keys=[created_by_id], lazy="selectin")
    reverses_movement = relationship(
        "InventoryMovement",
        remote_side="InventoryMovement.id",
        foreign_keys=[reverses_movement_id],
        viewonly=True,
        lazy="select",
    )


class InventoryTransfer(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    """Inter-warehouse transfer: dispatched (IN_TRANSIT), then RECEIVED or CANCELLED."""

    __tablename__ = "inventory_transfers"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["to_location_id", "to_warehouse_id"],
            ["locations.id", "locations.warehouse_id"],
            name="fk_inventory_transfers_to_location_warehouse",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["received_location_id", "to_warehouse_id"],
            ["locations.id", "locations.warehouse_id"],
            name="fk_inventory_transfers_received_location_warehouse",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("id", "customer_id", name="uq_inventory_transfers_id_customer_id"),
        sa.Index("ix_inventory_transfers_customer_status", "customer_id", "status"),
        sa.CheckConstraint("from_warehouse_id <> to_warehouse_id", name="different_warehouses"),
        sa.CheckConstraint(_in("status", TRANSFER_STATUSES), name="status_valid"),
        sa.CheckConstraint(
            "(status = 'RECEIVED') = (received_at IS NOT NULL) "
            "AND (status = 'RECEIVED') = (received_location_id IS NOT NULL)",
            name="received_coherent",
        ),
        sa.CheckConstraint(
            "(status = 'CANCELLED') = (cancelled_at IS NOT NULL) "
            "AND (status <> 'CANCELLED' OR cancelled_reason IS NOT NULL)",
            name="cancelled_coherent",
        ),
    )

    number: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        unique=True,
        server_default=number_default("TRF-", "inventory_transfer_number_seq"),
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    from_warehouse_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("warehouses.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    to_warehouse_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("warehouses.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    to_location_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
    status: Mapped[str] = mapped_column(
        sa.String(12), nullable=False, default="IN_TRANSIT", server_default="IN_TRANSIT"
    )
    notes: Mapped[str | None] = mapped_column(sa.String(1000), nullable=True)
    dispatched_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    dispatched_by_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    received_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    received_by_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    received_location_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    cancelled_reason: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)

    customer = relationship("Customer", lazy="selectin")
    from_warehouse = relationship("Warehouse", foreign_keys=[from_warehouse_id], lazy="selectin")
    to_warehouse = relationship("Warehouse", foreign_keys=[to_warehouse_id], lazy="selectin")
    to_location = _view("Location", "InventoryTransfer", "to_location_id")
    received_location = _view("Location", "InventoryTransfer", "received_location_id")
    dispatched_by = relationship("User", foreign_keys=[dispatched_by_id], lazy="selectin")
    received_by = relationship("User", foreign_keys=[received_by_id], lazy="selectin")
    lines: Mapped[list[InventoryTransferLine]] = relationship(
        back_populates="transfer",
        lazy="selectin",
        order_by="InventoryTransferLine.created_at, InventoryTransferLine.id",
        foreign_keys="InventoryTransferLine.transfer_id",
        primaryjoin="InventoryTransfer.id == InventoryTransferLine.transfer_id",
    )


class InventoryTransferLine(UUIDPrimaryKeyMixin, CreatedAtMixin, db.Model):
    __tablename__ = "inventory_transfer_lines"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["transfer_id", "customer_id"],
            ["inventory_transfers.id", "inventory_transfers.customer_id"],
            name="fk_inventory_transfer_lines_transfer_owner",
            ondelete="RESTRICT",
        ),
        _product_owner_fk("inventory_transfer_lines"),
        _lot_product_fk("inventory_transfer_lines"),
        _serial_product_fk("inventory_transfer_lines"),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
        sa.CheckConstraint("serial_id IS NULL OR quantity = 1", name="serial_single_unit"),
    )

    transfer_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    lot_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True)
    serial_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True)
    from_location_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("locations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)

    transfer: Mapped[InventoryTransfer] = relationship(
        back_populates="lines",
        foreign_keys=[transfer_id],
        primaryjoin="InventoryTransfer.id == InventoryTransferLine.transfer_id",
    )
    product = _view("Product", "InventoryTransferLine", "product_id")
    lot = _view("Lot", "InventoryTransferLine", "lot_id")
    serial = _view("Serial", "InventoryTransferLine", "serial_id")
    from_location = relationship("Location", foreign_keys=[from_location_id], lazy="selectin")


class InventoryReservation(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    """Reservation of AVAILABLE stock of a product in a warehouse (allocated FEFO)."""

    __tablename__ = "inventory_reservations"
    __table_args__ = (
        _product_owner_fk("inventory_reservations"),
        _lot_product_fk("inventory_reservations"),
        sa.UniqueConstraint("id", "customer_id", name="uq_inventory_reservations_id_customer_id"),
        sa.Index(
            "uq_inventory_reservations_active_reference",
            "reference_type",
            "reference_id",
            "product_id",
            "warehouse_id",
            unique=True,
            postgresql_where=sa.text("status = 'ACTIVE'"),
        ),
        sa.Index("ix_inventory_reservations_customer_status", "customer_id", "status"),
        sa.Index("ix_inventory_reservations_product_warehouse", "product_id", "warehouse_id"),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
        sa.CheckConstraint(_in("status", RESERVATION_STATUSES), name="status_valid"),
        sa.CheckConstraint(
            f"reference_type ~ '{RESERVATION_REFERENCE_TYPE_PATTERN}'",
            name="reference_type_format",
        ),
        sa.CheckConstraint("length(trim(reference_id)) > 0", name="reference_id_not_blank"),
        sa.CheckConstraint(
            "(status = 'RELEASED') = (released_at IS NOT NULL)", name="released_coherent"
        ),
        sa.CheckConstraint(
            "(status = 'CONSUMED') = (consumed_at IS NOT NULL)", name="consumed_coherent"
        ),
    )

    number: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        unique=True,
        server_default=number_default("RES-", "inventory_reservation_number_seq"),
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
    warehouse_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("warehouses.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    lot_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    status: Mapped[str] = mapped_column(
        sa.String(10), nullable=False, default="ACTIVE", server_default="ACTIVE"
    )
    reference_type: Mapped[str] = mapped_column(sa.String(30), nullable=False)
    reference_id: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    notes: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    consumed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    release_reason: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)

    customer = relationship("Customer", lazy="selectin")
    warehouse = relationship("Warehouse", lazy="selectin")
    product = _view("Product", "InventoryReservation", "product_id")
    lot = _view("Lot", "InventoryReservation", "lot_id")
    allocations: Mapped[list[InventoryReservationAllocation]] = relationship(
        back_populates="reservation",
        lazy="selectin",
        order_by="InventoryReservationAllocation.created_at, InventoryReservationAllocation.id",
        foreign_keys="InventoryReservationAllocation.reservation_id",
        primaryjoin="InventoryReservation.id == InventoryReservationAllocation.reservation_id",
    )


class InventoryReservationAllocation(UUIDPrimaryKeyMixin, CreatedAtMixin, db.Model):
    """Portion of a reservation held on a specific balance row."""

    __tablename__ = "inventory_reservation_allocations"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["reservation_id", "customer_id"],
            ["inventory_reservations.id", "inventory_reservations.customer_id"],
            name="fk_inventory_reservation_allocations_reservation_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["balance_id", "customer_id"],
            ["inventory_balances.id", "inventory_balances.customer_id"],
            name="fk_inventory_reservation_allocations_balance_owner",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "reservation_id", "balance_id", name="uq_inventory_reservation_allocations_balance"
        ),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
    )

    reservation_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    balance_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    location_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("locations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    lot_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("product_lots.id", ondelete="RESTRICT"), nullable=True
    )
    serial_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("product_serials.id", ondelete="RESTRICT"), nullable=True
    )
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)

    reservation: Mapped[InventoryReservation] = relationship(
        back_populates="allocations",
        foreign_keys=[reservation_id],
        primaryjoin="InventoryReservation.id == InventoryReservationAllocation.reservation_id",
    )
    balance = _view("InventoryBalance", "InventoryReservationAllocation", "balance_id")
    location = relationship("Location", foreign_keys=[location_id], lazy="selectin")
    lot = relationship("Lot", foreign_keys=[lot_id], lazy="selectin")
    serial = relationship("Serial", foreign_keys=[serial_id], lazy="selectin")
