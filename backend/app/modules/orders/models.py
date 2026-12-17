"""Operation requests (SOL), their lines and attachments, orders (PED), order lines and history
(Etapa 5).

Ownership follows the Etapa 4 pattern: every child row repeats ``customer_id`` and points to its
parent with a composite FK, products to ``(product_id, customer_id)`` and lots to
``(lot_id, product_id)``. In addition:

- an order points to its request with ``(request_id, customer_id, warehouse_id)``: same customer
  and warehouse as the approved request; ``request_id`` is UNIQUE (one order per request);
- an INBOUND request points to the receipt order it generated with
  ``(receipt_order_id, customer_id, warehouse_id)``; ``receipt_order_id`` is UNIQUE;
- an order line points to its request line with ``(request_line_id, product_id)`` and to its
  ACTIVE reservation with ``(reservation_id, customer_id)``.

``version`` on requests is the *business* content version (bumped by every edit and by a
withdrawal, so the approvals of the previous version stop counting). ``row_version`` is the ORM
optimistic-lock counter (``version_id_col``); writers must still lock rows with
``SELECT ... FOR UPDATE`` in the stable order request -> order -> lines -> reservations.

``order_events`` is append-only (trigger ``trg_order_events_immutable``).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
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

REQUEST_TYPES = ("DISPATCH", "PICKUP", "INBOUND")
ORDER_TYPES = ("DISPATCH", "PICKUP")
PRIORITIES = ("LOW", "NORMAL", "HIGH", "URGENT")
REQUEST_STATUSES = ("DRAFT", "SUBMITTED", "APPROVED", "CONVERTED", "REJECTED", "CANCELLED")
# Statuses in which the approval policy is frozen on the request.
REQUEST_SUBMITTED_STATUSES = ("SUBMITTED", "APPROVED", "CONVERTED", "REJECTED")
ORDER_STATUSES = (
    "BACKORDERED",
    "PARTIALLY_RESERVED",
    "RESERVED",
    "IN_PICKING",
    "PARTIALLY_PICKED",
    "PICKED",
    "PARTIALLY_SHIPPED",
    "SHIPPED",
    "CANCELLED",
)
ATTACHMENT_CONTENT_TYPES = ("image/jpeg", "image/png", "image/webp", "application/pdf")
ATTACHMENT_MAX_BYTES = 10 * 1024 * 1024
MAX_REQUEST_LINES = 200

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


def _view(target: str, cls_name: str, column: str, lazy: str = "selectin"):
    """Read-only many-to-one (the real constraint is a composite FK)."""
    return relationship(
        target,
        lazy=lazy,
        viewonly=True,
        primaryjoin=f"{cls_name}.{column} == {target}.id",
        foreign_keys=f"[{cls_name}.{column}]",
    )


class OperationRequest(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    """Customer request (dispatch, pickup or inbound) subject to approval.

    ``required_approvals`` (0 = the policy did not require approval) and ``self_approval_allowed``
    are frozen when the request is submitted and are NULL while it is a DRAFT (a withdrawal
    clears them).
    """

    __tablename__ = "operation_requests"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["receipt_order_id", "customer_id", "warehouse_id"],
            [
                "receipt_orders.id",
                "receipt_orders.customer_id",
                "receipt_orders.warehouse_id",
            ],
            name="fk_operation_requests_receipt_order_owner",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("id", "customer_id", name="uq_operation_requests_id_customer_id"),
        sa.UniqueConstraint(
            "id",
            "customer_id",
            "warehouse_id",
            name="uq_operation_requests_id_customer_warehouse",
        ),
        sa.Index("ix_operation_requests_customer_status", "customer_id", "status"),
        sa.Index("ix_operation_requests_status_created", "status", "created_at"),
        sa.Index("ix_operation_requests_customer_created", "customer_id", "created_at"),
        sa.CheckConstraint(_in("request_type", REQUEST_TYPES), name="request_type_valid"),
        sa.CheckConstraint(_in("priority", PRIORITIES), name="priority_valid"),
        sa.CheckConstraint(_in("status", REQUEST_STATUSES), name="status_valid"),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.CheckConstraint(
            "destination IS NULL OR jsonb_typeof(destination) = 'object'",
            name="destination_is_object",
        ),
        sa.CheckConstraint(
            "(request_type <> 'DISPATCH' OR destination IS NOT NULL) "
            "AND (request_type <> 'INBOUND' OR destination IS NULL)",
            name="destination_matches_type",
        ),
        sa.CheckConstraint(
            "(request_type = 'INBOUND') = (supplier_name IS NOT NULL) "
            "AND (supplier_name IS NULL OR length(trim(supplier_name)) > 0)",
            name="supplier_name_matches_type",
        ),
        sa.CheckConstraint(
            "(required_approvals IS NULL) = (self_approval_allowed IS NULL) "
            "AND (required_approvals IS NULL OR required_approvals BETWEEN 0 AND 3) "
            "AND (status <> 'DRAFT' OR required_approvals IS NULL) "
            "AND (status NOT IN ('SUBMITTED', 'APPROVED', 'CONVERTED', 'REJECTED') "
            "OR (required_approvals IS NOT NULL AND submitted_at IS NOT NULL))",
            name="frozen_policy_coherent",
        ),
        sa.CheckConstraint(
            "(status = 'REJECTED') = (rejection_reason IS NOT NULL)",
            name="rejection_coherent",
        ),
        sa.CheckConstraint(
            "(status = 'CANCELLED') = (cancelled_reason IS NOT NULL)",
            name="cancelled_coherent",
        ),
        sa.CheckConstraint(
            "(receipt_order_id IS NOT NULL) = (request_type = 'INBOUND' AND status = 'CONVERTED')",
            name="receipt_order_matches_type",
        ),
    )

    number: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        unique=True,
        server_default=number_default("SOL-", "operation_request_number_seq"),
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    request_type: Mapped[str] = mapped_column(sa.String(10), nullable=False)
    warehouse_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("warehouses.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    priority: Mapped[str] = mapped_column(
        sa.String(10), nullable=False, default="NORMAL", server_default="NORMAL"
    )
    required_date: Mapped[date | None] = mapped_column(sa.Date, nullable=True)
    status: Mapped[str] = mapped_column(
        sa.String(12), nullable=False, default="DRAFT", server_default="DRAFT"
    )
    version: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, default=1, server_default=sa.text("1")
    )
    requested_by_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    submitted_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    destination: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    supplier_name: Mapped[str | None] = mapped_column(sa.String(200), nullable=True)
    notes: Mapped[str | None] = mapped_column(sa.String(1000), nullable=True)
    required_approvals: Mapped[int | None] = mapped_column(sa.SmallInteger, nullable=True)
    self_approval_allowed: Mapped[bool | None] = mapped_column(sa.Boolean, nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    cancelled_reason: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    withdrawn_reason: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    receipt_order_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, unique=True)
    row_version: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("1")
    )

    __mapper_args__ = {"version_id_col": row_version}  # noqa: RUF012

    customer = relationship("Customer", lazy="selectin")
    warehouse = relationship("Warehouse", lazy="selectin")
    requested_by = relationship("User", foreign_keys=[requested_by_id], lazy="selectin")
    receipt_order = _view("ReceiptOrder", "OperationRequest", "receipt_order_id")
    lines: Mapped[list[OperationRequestLine]] = relationship(
        back_populates="request",
        lazy="selectin",
        cascade="all, delete-orphan",
        order_by="OperationRequestLine.created_at, OperationRequestLine.id",
        foreign_keys="OperationRequestLine.request_id",
        primaryjoin="OperationRequest.id == OperationRequestLine.request_id",
    )
    attachments: Mapped[list[RequestAttachment]] = relationship(
        back_populates="request",
        lazy="selectin",
        order_by="RequestAttachment.uploaded_at, RequestAttachment.id",
        foreign_keys="RequestAttachment.request_id",
        primaryjoin="OperationRequest.id == RequestAttachment.request_id",
    )
    approvals = relationship(
        "RequestApproval",
        back_populates="request",
        lazy="selectin",
        order_by="RequestApproval.decided_at, RequestApproval.id",
        foreign_keys="RequestApproval.request_id",
        primaryjoin="OperationRequest.id == RequestApproval.request_id",
    )
    order: Mapped[Order | None] = relationship(
        lazy="selectin",
        viewonly=True,
        uselist=False,
        primaryjoin="OperationRequest.id == Order.request_id",
        foreign_keys="Order.request_id",
    )


class OperationRequestLine(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    """Requested product (optionally a specific lot) of a request. Replaced as a whole in DRAFT."""

    __tablename__ = "operation_request_lines"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["request_id", "customer_id"],
            ["operation_requests.id", "operation_requests.customer_id"],
            name="fk_operation_request_lines_request_owner",
            ondelete="RESTRICT",
        ),
        _product_owner_fk("operation_request_lines"),
        _lot_product_fk("operation_request_lines"),
        sa.UniqueConstraint("id", "product_id", name="uq_operation_request_lines_id_product_id"),
        sa.Index(
            "uq_operation_request_lines_request_product_lot",
            "request_id",
            "product_id",
            "lot_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
    )

    request_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    lot_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, index=True)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    notes: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)

    request: Mapped[OperationRequest] = relationship(
        back_populates="lines",
        foreign_keys=[request_id],
        primaryjoin="OperationRequest.id == OperationRequestLine.request_id",
    )
    product = _view("Product", "OperationRequestLine", "product_id")
    lot = _view("Lot", "OperationRequestLine", "lot_id")


class RequestAttachment(UUIDPrimaryKeyMixin, db.Model):
    """File attached to a request (PDF / image). Never deleted."""

    __tablename__ = "request_attachments"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["request_id", "customer_id"],
            ["operation_requests.id", "operation_requests.customer_id"],
            name="fk_request_attachments_request_owner",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("length(trim(file_name)) > 0", name="file_name_not_blank"),
        sa.CheckConstraint(
            _in("content_type", ATTACHMENT_CONTENT_TYPES), name="content_type_valid"
        ),
        sa.CheckConstraint(
            f"size_bytes > 0 AND size_bytes <= {ATTACHMENT_MAX_BYTES}", name="size_valid"
        ),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
    )

    request_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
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

    request: Mapped[OperationRequest] = relationship(
        back_populates="attachments",
        foreign_keys=[request_id],
        primaryjoin="OperationRequest.id == RequestAttachment.request_id",
    )
    uploaded_by = relationship("User", foreign_keys=[uploaded_by_id], lazy="selectin")


class Order(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    """Outbound order (dispatch or pickup) created when a request is approved."""

    __tablename__ = "orders"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["request_id", "customer_id", "warehouse_id"],
            [
                "operation_requests.id",
                "operation_requests.customer_id",
                "operation_requests.warehouse_id",
            ],
            name="fk_orders_request_owner",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("id", "customer_id", name="uq_orders_id_customer_id"),
        sa.UniqueConstraint(
            "id", "customer_id", "warehouse_id", name="uq_orders_id_customer_warehouse"
        ),
        sa.Index("ix_orders_customer_status", "customer_id", "status"),
        sa.Index("ix_orders_status_created", "status", "created_at"),
        sa.Index("ix_orders_customer_created", "customer_id", "created_at"),
        sa.CheckConstraint(_in("order_type", ORDER_TYPES), name="order_type_valid"),
        sa.CheckConstraint(_in("priority", PRIORITIES), name="priority_valid"),
        sa.CheckConstraint(_in("status", ORDER_STATUSES), name="status_valid"),
        sa.CheckConstraint(
            "destination IS NULL OR jsonb_typeof(destination) = 'object'",
            name="destination_is_object",
        ),
        sa.CheckConstraint(
            "order_type <> 'DISPATCH' OR destination IS NOT NULL",
            name="destination_matches_type",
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
        server_default=number_default("PED-", "order_number_seq"),
    )
    request_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, unique=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    order_type: Mapped[str] = mapped_column(sa.String(10), nullable=False)
    warehouse_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("warehouses.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    priority: Mapped[str] = mapped_column(
        sa.String(10), nullable=False, default="NORMAL", server_default="NORMAL"
    )
    required_date: Mapped[date | None] = mapped_column(sa.Date, nullable=True)
    destination: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(
        sa.String(20), nullable=False, default="BACKORDERED", server_default="BACKORDERED"
    )
    notes: Mapped[str | None] = mapped_column(sa.String(1000), nullable=True)
    cancelled_reason: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    row_version: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("1")
    )

    __mapper_args__ = {"version_id_col": row_version}  # noqa: RUF012

    customer = relationship("Customer", lazy="selectin")
    warehouse = relationship("Warehouse", lazy="selectin")
    request = _view("OperationRequest", "Order", "request_id")
    lines: Mapped[list[OrderLine]] = relationship(
        back_populates="order",
        lazy="selectin",
        order_by="OrderLine.created_at, OrderLine.id",
        foreign_keys="OrderLine.order_id",
        primaryjoin="Order.id == OrderLine.order_id",
    )
    shipments = relationship(
        "Shipment",
        lazy="selectin",
        viewonly=True,
        order_by="Shipment.created_at, Shipment.id",
        foreign_keys="Shipment.order_id",
        primaryjoin="Order.id == Shipment.order_id",
    )
    picking_orders = relationship(
        "PickingOrder",
        lazy="selectin",
        viewonly=True,
        order_by="PickingOrder.created_at, PickingOrder.id",
        foreign_keys="PickingOrder.order_id",
        primaryjoin="Order.id == PickingOrder.order_id",
    )


class OrderLine(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    """Product line of an order with its approved, picked, short (accepted) and shipped quantities.

    ``pending = approved - picked - short``; ``shipped <= picked`` (Etapa 6) and
    ``returned <= shipped`` (returned goods go to a RETURNS location, not back to the reservation).
    ``reservation_id`` is the ACTIVE reservation of the line
    (``reference_type = 'order_line'``, ``reference_id = id``), NULL when nothing is reserved.
    """

    __tablename__ = "order_lines"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["order_id", "customer_id"],
            ["orders.id", "orders.customer_id"],
            name="fk_order_lines_order_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["request_line_id", "product_id"],
            ["operation_request_lines.id", "operation_request_lines.product_id"],
            name="fk_order_lines_request_line_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reservation_id", "customer_id"],
            ["inventory_reservations.id", "inventory_reservations.customer_id"],
            name="fk_order_lines_reservation_owner",
            ondelete="RESTRICT",
        ),
        _product_owner_fk("order_lines"),
        _lot_product_fk("order_lines"),
        sa.UniqueConstraint("id", "order_id", "product_id", name="uq_order_lines_id_order_product"),
        sa.CheckConstraint("requested_quantity > 0", name="requested_positive"),
        sa.CheckConstraint("approved_quantity >= 0", name="approved_not_negative"),
        sa.CheckConstraint(
            "approved_quantity <= requested_quantity", name="approved_within_requested"
        ),
        sa.CheckConstraint("picked_quantity >= 0", name="picked_not_negative"),
        sa.CheckConstraint("short_quantity >= 0", name="short_not_negative"),
        sa.CheckConstraint(
            "picked_quantity + short_quantity <= approved_quantity",
            name="picked_short_within_approved",
        ),
        sa.CheckConstraint("shipped_quantity >= 0", name="shipped_not_negative"),
        sa.CheckConstraint("returned_quantity >= 0", name="returned_not_negative"),
        sa.CheckConstraint("shipped_quantity <= picked_quantity", name="shipped_within_picked"),
        sa.CheckConstraint("returned_quantity <= shipped_quantity", name="returned_within_shipped"),
        sa.CheckConstraint("delivered_quantity >= 0", name="delivered_not_negative"),
        sa.CheckConstraint(
            "delivered_quantity <= shipped_quantity", name="delivered_within_shipped"
        ),
    )

    order_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    request_line_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, unique=True)
    product_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    lot_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, index=True)
    requested_quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    approved_quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    picked_quantity: Mapped[Decimal] = mapped_column(
        QTY, nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )
    short_quantity: Mapped[Decimal] = mapped_column(
        QTY, nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )
    shipped_quantity: Mapped[Decimal] = mapped_column(
        QTY, nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )
    returned_quantity: Mapped[Decimal] = mapped_column(
        QTY, nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )
    # Etapa 7 (informative): units delivered; only grows (``trg_order_lines_delivered_monotonic``).
    delivered_quantity: Mapped[Decimal] = mapped_column(
        QTY, nullable=False, default=Decimal("0"), server_default=sa.text("0")
    )
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, unique=True)
    row_version: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("1")
    )

    __mapper_args__ = {"version_id_col": row_version}  # noqa: RUF012

    order: Mapped[Order] = relationship(
        back_populates="lines",
        foreign_keys=[order_id],
        primaryjoin="Order.id == OrderLine.order_id",
    )
    product = _view("Product", "OrderLine", "product_id")
    lot = _view("Lot", "OrderLine", "lot_id")
    reservation = _view("InventoryReservation", "OrderLine", "reservation_id")
    request_line = _view("OperationRequestLine", "OrderLine", "request_line_id", lazy="select")


class OrderEvent(UUIDPrimaryKeyMixin, CreatedAtMixin, db.Model):
    """History entry of an order (status changes, allocations, picking...). Append-only."""

    __tablename__ = "order_events"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["order_id", "customer_id"],
            ["orders.id", "orders.customer_id"],
            name="fk_order_events_order_owner",
            ondelete="RESTRICT",
        ),
        sa.Index("ix_order_events_order_created", "order_id", "created_at"),
        sa.CheckConstraint("length(trim(event_type)) > 0", name="event_type_not_blank"),
        sa.CheckConstraint(
            "from_status IS NULL OR " + _in("from_status", ORDER_STATUSES),
            name="from_status_valid",
        ),
        sa.CheckConstraint(
            "to_status IS NULL OR " + _in("to_status", ORDER_STATUSES), name="to_status_valid"
        ),
        sa.CheckConstraint("jsonb_typeof(data) = 'object'", name="data_is_object"),
    )

    order_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(sa.String(40), nullable=False)
    from_status: Mapped[str | None] = mapped_column(sa.String(20), nullable=True)
    to_status: Mapped[str | None] = mapped_column(sa.String(20), nullable=True)
    # RESTRICT (not SET NULL): the row is immutable and NULL means "the system".
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(sa.String(1000), nullable=True)
    data: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa.text("'{}'::jsonb")
    )

    actor = relationship("User", foreign_keys=[actor_id], lazy="selectin")
