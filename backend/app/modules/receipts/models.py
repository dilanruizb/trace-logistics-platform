"""Receipt orders, receipts (confirmed goods-in), evidences and discrepancies (Etapa 4).

Ownership is enforced with composite foreign keys: every child row repeats ``customer_id`` and
points to ``(parent_id, customer_id)``, products to ``(product_id, customer_id)``, lots and serials
to ``(id, product_id)`` and locations to ``(location_id, warehouse_id)``, so a receipt can never
mix customers, products of another customer, lots of another product or locations of another
warehouse. References to products use ``ON UPDATE RESTRICT``: a product with operational history
cannot change owner.

Document numbers come from PostgreSQL sequences (``REC-000001``, ``RCP-000001``, ``DIF-000001``).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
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

RECEIPT_ORDER_STATUSES = ("OPEN", "PARTIALLY_RECEIVED", "RECEIVED", "CLOSED", "CANCELLED")
DISCREPANCY_TYPES = ("SHORTAGE", "OVERAGE", "DAMAGED", "UNEXPECTED_PRODUCT")
DISCREPANCY_STATUSES = ("OPEN", "RESOLVED")
HELD_STATUSES = ("INSPECTION", "BLOCKED")
DISCREPANCY_RESOLUTIONS = (
    "RELEASE_TO_AVAILABLE",
    "KEEP_BLOCKED",
    "RETURN_TO_SUPPLIER",
    "WRITE_OFF",
    "ACCEPT_SHORTAGE",
)
EVIDENCE_CONTENT_TYPES = ("image/jpeg", "image/png", "image/webp", "application/pdf")
EVIDENCE_MAX_BYTES = 10 * 1024 * 1024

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


def _product_rel(cls_name: str):
    return relationship(
        "Product",
        lazy="selectin",
        viewonly=True,
        primaryjoin=f"{cls_name}.product_id == Product.id",
        foreign_keys=f"[{cls_name}.product_id]",
    )


class ReceiptOrder(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    """Expected goods-in for a customer at a warehouse."""

    __tablename__ = "receipt_orders"
    __table_args__ = (
        sa.UniqueConstraint("id", "customer_id", name="uq_receipt_orders_id_customer_id"),
        sa.UniqueConstraint(
            "id", "customer_id", "warehouse_id", name="uq_receipt_orders_id_customer_warehouse"
        ),
        sa.Index("ix_receipt_orders_customer_status", "customer_id", "status"),
        sa.CheckConstraint(_in("status", RECEIPT_ORDER_STATUSES), name="status_valid"),
        sa.CheckConstraint("length(trim(supplier_name)) > 0", name="supplier_name_not_blank"),
        sa.CheckConstraint(
            "(status = 'CLOSED') = (closed_at IS NOT NULL) "
            "AND (status <> 'CLOSED' OR closed_reason IS NOT NULL)",
            name="closed_coherent",
        ),
        sa.CheckConstraint(
            "(status = 'CANCELLED') = (cancelled_at IS NOT NULL)", name="cancelled_coherent"
        ),
    )

    number: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        unique=True,
        server_default=number_default("REC-", "receipt_order_number_seq"),
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    warehouse_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("warehouses.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    supplier_name: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    supplier_reference: Mapped[str | None] = mapped_column(sa.String(100), nullable=True)
    expected_date: Mapped[date | None] = mapped_column(sa.Date, nullable=True)
    status: Mapped[str] = mapped_column(
        sa.String(20), nullable=False, default="OPEN", server_default="OPEN"
    )
    notes: Mapped[str | None] = mapped_column(sa.String(1000), nullable=True)
    closed_reason: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)

    customer = relationship("Customer", lazy="selectin")
    warehouse = relationship("Warehouse", lazy="selectin")
    lines: Mapped[list[ReceiptOrderLine]] = relationship(
        back_populates="receipt_order",
        lazy="selectin",
        order_by="ReceiptOrderLine.created_at, ReceiptOrderLine.id",
        foreign_keys="ReceiptOrderLine.receipt_order_id",
        primaryjoin="ReceiptOrder.id == ReceiptOrderLine.receipt_order_id",
    )


class ReceiptOrderLine(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    """Expected product of a receipt order, with the received totals accumulated by the service."""

    __tablename__ = "receipt_order_lines"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["receipt_order_id", "customer_id"],
            ["receipt_orders.id", "receipt_orders.customer_id"],
            name="fk_receipt_order_lines_order_owner",
            ondelete="RESTRICT",
        ),
        _product_owner_fk("receipt_order_lines"),
        sa.UniqueConstraint(
            "receipt_order_id", "product_id", name="uq_receipt_order_lines_order_product"
        ),
        sa.UniqueConstraint("id", "product_id", name="uq_receipt_order_lines_id_product_id"),
        sa.CheckConstraint("expected_quantity > 0", name="expected_positive"),
        sa.CheckConstraint("accepted_quantity >= 0", name="accepted_not_negative"),
        sa.CheckConstraint("damaged_quantity >= 0", name="damaged_not_negative"),
        sa.CheckConstraint("overage_quantity >= 0", name="overage_not_negative"),
    )

    receipt_order_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    expected_quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    accepted_quantity: Mapped[Decimal] = mapped_column(
        QTY, nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )
    damaged_quantity: Mapped[Decimal] = mapped_column(
        QTY, nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )
    overage_quantity: Mapped[Decimal] = mapped_column(
        QTY, nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )
    notes: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)

    receipt_order: Mapped[ReceiptOrder] = relationship(
        back_populates="lines",
        foreign_keys=[receipt_order_id],
        primaryjoin="ReceiptOrder.id == ReceiptOrderLine.receipt_order_id",
    )
    product = _product_rel("ReceiptOrderLine")


class Receipt(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    """Confirmed goods-in against a receipt order (creates RECEIPT movements)."""

    __tablename__ = "receipts"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["receipt_order_id", "customer_id", "warehouse_id"],
            [
                "receipt_orders.id",
                "receipt_orders.customer_id",
                "receipt_orders.warehouse_id",
            ],
            name="fk_receipts_order_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["location_id", "warehouse_id"],
            ["locations.id", "locations.warehouse_id"],
            name="fk_receipts_location_warehouse",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("id", "customer_id", name="uq_receipts_id_customer_id"),
        # Idempotency of POST /receipt-orders/{id}/receipts: one receipt per client key.
        sa.UniqueConstraint(
            "customer_id", "idempotency_key", name="uq_receipts_customer_idempotency_key"
        ),
        sa.CheckConstraint(
            "idempotency_key ~ '^[A-Za-z0-9_-]{8,64}$'", name="idempotency_key_format"
        ),
        sa.CheckConstraint("request_hash ~ '^[0-9a-f]{64}$'", name="request_hash_format"),
        sa.Index("ix_receipts_customer_received_at", "customer_id", "received_at"),
    )

    number: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        unique=True,
        server_default=number_default("RCP-", "receipt_number_seq"),
    )
    receipt_order_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    warehouse_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("warehouses.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    location_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    received_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    received_by_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(sa.String(1000), nullable=True)
    # ``Idempotency-Key`` header (unique per customer) and SHA-256 hex of the normalized request
    # (body + order) to tell a replay from a conflicting reuse of the key.
    idempotency_key: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    request_hash: Mapped[str] = mapped_column(sa.CHAR(64), nullable=False)

    customer = relationship("Customer", lazy="selectin")
    warehouse = relationship("Warehouse", lazy="selectin")
    location = relationship(
        "Location",
        lazy="selectin",
        foreign_keys=[location_id],
        primaryjoin="Receipt.location_id == Location.id",
        viewonly=True,
    )
    receipt_order = relationship(
        "ReceiptOrder",
        lazy="selectin",
        foreign_keys=[receipt_order_id],
        primaryjoin="Receipt.receipt_order_id == ReceiptOrder.id",
        viewonly=True,
    )
    received_by = relationship("User", foreign_keys=[received_by_id], lazy="selectin")
    lines: Mapped[list[ReceiptLine]] = relationship(
        back_populates="receipt",
        lazy="selectin",
        order_by="ReceiptLine.created_at, ReceiptLine.id",
        foreign_keys="ReceiptLine.receipt_id",
        primaryjoin="Receipt.id == ReceiptLine.receipt_id",
    )
    evidences: Mapped[list[ReceiptEvidence]] = relationship(
        back_populates="receipt",
        lazy="selectin",
        order_by="ReceiptEvidence.uploaded_at, ReceiptEvidence.id",
        foreign_keys="ReceiptEvidence.receipt_id",
        primaryjoin="Receipt.id == ReceiptEvidence.receipt_id",
    )


class ReceiptLine(UUIDPrimaryKeyMixin, CreatedAtMixin, db.Model):
    """Received product of a receipt: good (``quantity``) and damaged units.

    ``accepted_quantity`` went to AVAILABLE, ``overage_quantity`` to INSPECTION; for products not in
    the order (``order_line_id`` NULL) everything good goes to INSPECTION.
    """

    __tablename__ = "receipt_lines"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["receipt_id", "customer_id"],
            ["receipts.id", "receipts.customer_id"],
            name="fk_receipt_lines_receipt_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["order_line_id", "product_id"],
            ["receipt_order_lines.id", "receipt_order_lines.product_id"],
            name="fk_receipt_lines_order_line_product",
            ondelete="RESTRICT",
        ),
        _product_owner_fk("receipt_lines"),
        _lot_product_fk("receipt_lines"),
        sa.UniqueConstraint("id", "customer_id", name="uq_receipt_lines_id_customer_id"),
        sa.CheckConstraint("quantity >= 0", name="quantity_not_negative"),
        sa.CheckConstraint("damaged_quantity >= 0", name="damaged_not_negative"),
        sa.CheckConstraint("accepted_quantity >= 0", name="accepted_not_negative"),
        sa.CheckConstraint("overage_quantity >= 0", name="overage_not_negative"),
        sa.CheckConstraint("quantity + damaged_quantity > 0", name="something_received"),
        sa.CheckConstraint(
            "accepted_quantity + overage_quantity <= quantity", name="split_within_quantity"
        ),
    )

    receipt_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    order_line_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, index=True)
    product_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    lot_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, index=True)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    damaged_quantity: Mapped[Decimal] = mapped_column(
        QTY, nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )
    accepted_quantity: Mapped[Decimal] = mapped_column(
        QTY, nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )
    overage_quantity: Mapped[Decimal] = mapped_column(
        QTY, nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("locations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    notes: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)

    receipt: Mapped[Receipt] = relationship(
        back_populates="lines",
        foreign_keys=[receipt_id],
        primaryjoin="Receipt.id == ReceiptLine.receipt_id",
    )
    product = _product_rel("ReceiptLine")
    lot = relationship(
        "Lot",
        lazy="selectin",
        viewonly=True,
        primaryjoin="ReceiptLine.lot_id == Lot.id",
        foreign_keys=[lot_id],
    )
    location = relationship("Location", lazy="selectin")
    serials: Mapped[list[ReceiptLineSerial]] = relationship(
        back_populates="receipt_line",
        lazy="selectin",
        order_by="ReceiptLineSerial.is_damaged, ReceiptLineSerial.created_at, ReceiptLineSerial.id",
        foreign_keys="ReceiptLineSerial.receipt_line_id",
        primaryjoin="ReceiptLine.id == ReceiptLineSerial.receipt_line_id",
    )


class ReceiptLineSerial(UUIDPrimaryKeyMixin, CreatedAtMixin, db.Model):
    """Serial number received in a receipt line (good or damaged)."""

    __tablename__ = "receipt_line_serials"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["receipt_line_id", "customer_id"],
            ["receipt_lines.id", "receipt_lines.customer_id"],
            name="fk_receipt_line_serials_line_owner",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "receipt_line_id", "serial_id", name="uq_receipt_line_serials_line_serial"
        ),
    )

    receipt_line_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    serial_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid,
        sa.ForeignKey("product_serials.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    is_damaged: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=False, server_default=sa.text("false")
    )

    receipt_line: Mapped[ReceiptLine] = relationship(
        back_populates="serials",
        foreign_keys=[receipt_line_id],
        primaryjoin="ReceiptLine.id == ReceiptLineSerial.receipt_line_id",
    )
    serial = relationship("Serial", lazy="selectin")


class ReceiptEvidence(UUIDPrimaryKeyMixin, db.Model):
    """File attached to a receipt (photo / PDF). Never deleted."""

    __tablename__ = "receipt_evidences"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["receipt_id", "customer_id"],
            ["receipts.id", "receipts.customer_id"],
            name="fk_receipt_evidences_receipt_owner",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("length(trim(file_name)) > 0", name="file_name_not_blank"),
        sa.CheckConstraint(_in("content_type", EVIDENCE_CONTENT_TYPES), name="content_type_valid"),
        sa.CheckConstraint(
            f"size_bytes > 0 AND size_bytes <= {EVIDENCE_MAX_BYTES}", name="size_valid"
        ),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
    )

    receipt_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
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

    receipt: Mapped[Receipt] = relationship(
        back_populates="evidences",
        foreign_keys=[receipt_id],
        primaryjoin="Receipt.id == ReceiptEvidence.receipt_id",
    )
    uploaded_by = relationship("User", foreign_keys=[uploaded_by_id], lazy="selectin")


class ReceiptDiscrepancy(UUIDPrimaryKeyMixin, CreatedAtMixin, db.Model):
    """Difference detected in a receipt. Held goods (INSPECTION/BLOCKED) stay unavailable."""

    __tablename__ = "receipt_discrepancies"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["receipt_order_id", "customer_id", "warehouse_id"],
            [
                "receipt_orders.id",
                "receipt_orders.customer_id",
                "receipt_orders.warehouse_id",
            ],
            name="fk_receipt_discrepancies_order_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["receipt_id", "customer_id"],
            ["receipts.id", "receipts.customer_id"],
            name="fk_receipt_discrepancies_receipt_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["location_id", "warehouse_id"],
            ["locations.id", "locations.warehouse_id"],
            name="fk_receipt_discrepancies_location_warehouse",
            ondelete="RESTRICT",
        ),
        # Target of the ownership FK of incidents (Etapa 8).
        sa.UniqueConstraint("id", "customer_id", name="uq_receipt_discrepancies_id_customer_id"),
        _product_owner_fk("receipt_discrepancies"),
        _lot_product_fk("receipt_discrepancies"),
        _serial_product_fk("receipt_discrepancies"),
        sa.Index("ix_receipt_discrepancies_customer_status", "customer_id", "status"),
        sa.CheckConstraint(_in("discrepancy_type", DISCREPANCY_TYPES), name="type_valid"),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
        sa.CheckConstraint(
            "held_status IS NULL OR " + _in("held_status", HELD_STATUSES),
            name="held_status_valid",
        ),
        sa.CheckConstraint(
            "(discrepancy_type = 'SHORTAGE') = (held_status IS NULL)",
            name="held_status_matches_type",
        ),
        sa.CheckConstraint(
            "(held_status IS NULL) = (location_id IS NULL)", name="held_location_coherent"
        ),
        sa.CheckConstraint(_in("status", DISCREPANCY_STATUSES), name="status_valid"),
        sa.CheckConstraint(
            "resolution IS NULL OR " + _in("resolution", DISCREPANCY_RESOLUTIONS),
            name="resolution_valid",
        ),
        sa.CheckConstraint(
            "(status = 'RESOLVED') = (resolution IS NOT NULL) "
            "AND (status = 'RESOLVED') = (resolved_at IS NOT NULL)",
            name="resolution_coherent",
        ),
        sa.CheckConstraint(
            "resolution IS NULL OR "
            "(discrepancy_type = 'SHORTAGE') = (resolution = 'ACCEPT_SHORTAGE')",
            name="resolution_matches_type",
        ),
    )

    number: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        unique=True,
        server_default=number_default("DIF-", "discrepancy_number_seq"),
    )
    receipt_order_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    receipt_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    warehouse_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("warehouses.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    lot_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True)
    serial_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True)
    discrepancy_type: Mapped[str] = mapped_column(sa.String(20), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    held_status: Mapped[str | None] = mapped_column(sa.String(12), nullable=True)
    location_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True)
    status: Mapped[str] = mapped_column(
        sa.String(10), nullable=False, default="OPEN", server_default="OPEN"
    )
    resolution: Mapped[str | None] = mapped_column(sa.String(25), nullable=True)
    resolution_notes: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    resolved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    customer = relationship("Customer", lazy="selectin")
    product = _product_rel("ReceiptDiscrepancy")
    lot = relationship(
        "Lot",
        lazy="selectin",
        viewonly=True,
        primaryjoin="ReceiptDiscrepancy.lot_id == Lot.id",
        foreign_keys=[lot_id],
    )
    serial = relationship(
        "Serial",
        lazy="selectin",
        viewonly=True,
        primaryjoin="ReceiptDiscrepancy.serial_id == Serial.id",
        foreign_keys=[serial_id],
    )
    location = relationship(
        "Location",
        lazy="selectin",
        viewonly=True,
        primaryjoin="ReceiptDiscrepancy.location_id == Location.id",
        foreign_keys=[location_id],
    )
    receipt_order = relationship(
        "ReceiptOrder",
        lazy="selectin",
        viewonly=True,
        primaryjoin="ReceiptDiscrepancy.receipt_order_id == ReceiptOrder.id",
        foreign_keys=[receipt_order_id],
    )
    receipt = relationship(
        "Receipt",
        lazy="selectin",
        viewonly=True,
        primaryjoin="ReceiptDiscrepancy.receipt_id == Receipt.id",
        foreign_keys=[receipt_id],
    )
    resolved_by = relationship("User", foreign_keys=[resolved_by_id], lazy="selectin")
