"""Customer portal: overview counters and downloadable documents.

External users are forced to their own customer. Internal users must name the customer explicitly
(``customer_id``, 422 if missing) and it must be inside their scope. Voided evidences and dispatch
documents (a dispatch can mix customers) are never listed nor served; anything outside the scope
is a 404.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import sqlalchemy as sa

from app.core import uploads
from app.core.errors import NotFoundError, ValidationError, field_error
from app.core.permissions import AuthContext
from app.core.tenancy import resolve_target_customer
from app.extensions import db
from app.modules.carriers.models import Carrier
from app.modules.deliveries.models import DeliveryAttempt, DeliveryEvidence
from app.modules.incidents.models import Incident, IncidentEvidence
from app.modules.inventory.models import InventoryBalance
from app.modules.orders.models import OperationRequest, Order, RequestAttachment
from app.modules.receipts.models import Receipt, ReceiptEvidence
from app.modules.reports.filters import READ, reject_carrier
from app.modules.shipments.models import Shipment

OPEN_ORDER_EXCLUDED = ("SHIPPED", "CANCELLED")
IN_TRANSIT_STATUSES = ("DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY", "FAILED_DELIVERY")
CLOSED_INCIDENT_STATUSES = ("RESOLVED", "CLOSED")
PHYSICAL_STATUSES = ("AVAILABLE", "BLOCKED", "INSPECTION")
RECENT_DELIVERIES = 5
DOCUMENT_NOT_FOUND = "El documento no existe."


def _customer(ctx: AuthContext, args: dict[str, Any]) -> uuid.UUID:
    reject_carrier(ctx)
    customer_id = resolve_target_customer(ctx, READ, args.get("customer_id"))
    if customer_id is None:
        message = "Indique el cliente (customer_id)."
        raise ValidationError(message, details=field_error("customer_id", message))
    return customer_id


def _dec(value: Any) -> str:
    return format(Decimal(value or 0).quantize(Decimal("0.001")), "f")


def overview(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    customer_id = _customer(ctx, args)
    b = InventoryBalance

    def total(condition: Any, value: Any = b.quantity) -> Any:
        return sa.func.coalesce(sa.func.sum(sa.case((condition, value), else_=0)), 0)

    stock = (
        db.session.execute(
            sa.select(
                total(b.stock_status.in_(PHYSICAL_STATUSES)).label("on_hand"),
                total(b.stock_status == "AVAILABLE", b.quantity - b.reserved_quantity).label(
                    "available"
                ),
                sa.func.coalesce(sa.func.sum(b.reserved_quantity), 0).label("reserved"),
                total(b.stock_status == "BLOCKED").label("blocked"),
                total(b.stock_status == "INSPECTION").label("inspection"),
            ).where(b.customer_id == customer_id)
        )
        .mappings()
        .one()
    )
    open_orders = db.session.scalar(
        sa.select(sa.func.count()).where(
            Order.customer_id == customer_id, Order.status.not_in(OPEN_ORDER_EXCLUDED)
        )
    )
    in_transit = db.session.scalar(
        sa.select(sa.func.count()).where(
            Shipment.customer_id == customer_id, Shipment.status.in_(IN_TRANSIT_STATUSES)
        )
    )
    open_incidents = db.session.scalar(
        sa.select(sa.func.count()).where(
            Incident.customer_id == customer_id, Incident.status.not_in(CLOSED_INCIDENT_STATUSES)
        )
    )
    a = DeliveryAttempt
    recent = db.session.execute(
        sa.select(
            Shipment.number.label("shipment_number"),
            Shipment.tracking_code.label("tracking_code"),
            Order.number.label("order_number"),
            Carrier.name.label("carrier"),
            a.result.label("result"),
            a.attempted_at.label("delivered_at"),
            a.receiver_name.label("receiver_name"),
        )
        .select_from(a)
        .join(Shipment, Shipment.id == a.shipment_id)
        .join(Order, Order.id == Shipment.order_id)
        .outerjoin(Carrier, Carrier.id == a.carrier_id)
        .where(a.customer_id == customer_id, a.result.in_(("DELIVERED", "PARTIAL")))
        .order_by(a.attempted_at.desc(), a.id)
        .limit(RECENT_DELIVERIES)
    ).mappings()
    return {
        "stock": {key: _dec(stock[key]) for key in stock},
        "open_orders": int(open_orders or 0),
        "shipments_in_transit": int(in_transit or 0),
        "recent_deliveries": [
            {**row, "delivered_at": row["delivered_at"].isoformat()} for row in recent
        ],
        "open_incidents": int(open_incidents or 0),
        "generated_at": datetime.now(UTC),
    }


# --------------------------------------------------------------------------------------------- #
# Documents
# --------------------------------------------------------------------------------------------- #
@dataclass(frozen=True)
class _Kind:
    model: Any
    area: str
    reference: Any  # selectable column with the number of the owner document
    owner: Any  # table / entity to join for the reference
    owner_fk: Any
    time_column: Any
    voidable: bool


KINDS: dict[str, _Kind] = {
    "request_attachment": _Kind(
        RequestAttachment,
        "requests",
        OperationRequest.number,
        OperationRequest,
        RequestAttachment.request_id,
        RequestAttachment.uploaded_at,
        False,
    ),
    "receipt_evidence": _Kind(
        ReceiptEvidence,
        "receipts",
        Receipt.number,
        Receipt,
        ReceiptEvidence.receipt_id,
        ReceiptEvidence.uploaded_at,
        False,
    ),
    "delivery_evidence": _Kind(
        DeliveryEvidence,
        "deliveries",
        Shipment.number,
        Shipment,
        DeliveryEvidence.shipment_id,
        DeliveryEvidence.uploaded_at,
        True,
    ),
    "incident_evidence": _Kind(
        IncidentEvidence,
        "incidents",
        Incident.number,
        Incident,
        IncidentEvidence.incident_id,
        IncidentEvidence.uploaded_at,
        True,
    ),
}


def _kind_select(name: str, kind: _Kind, customer_id: uuid.UUID) -> sa.Select:
    m = kind.model
    stmt = (
        sa.select(
            sa.literal_column(f"'{name}'").label("kind"),  # constant, never user input
            m.id.label("id"),
            m.file_name.label("file_name"),
            m.content_type.label("content_type"),
            m.size_bytes.label("size_bytes"),
            kind.time_column.label("created_at"),
            kind.reference.label("reference"),
        )
        .select_from(m)
        .join(kind.owner, kind.owner.id == kind.owner_fk)
        .where(m.customer_id == customer_id)
    )
    if kind.voidable:
        stmt = stmt.where(m.voided_at.is_(None))
    return stmt


def list_documents(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    customer_id = _customer(ctx, args)
    names = [args["kind"]] if args.get("kind") else list(KINDS)
    union = sa.union_all(*(_kind_select(name, KINDS[name], customer_id) for name in names))
    documents = union.subquery("documents")
    total = int(db.session.scalar(sa.select(sa.func.count()).select_from(documents)) or 0)
    page, page_size = args["page"], args["page_size"]
    rows = db.session.execute(
        sa.select(documents)
        .order_by(documents.c.created_at.desc(), documents.c.id)
        .limit(page_size)
        .offset((page - 1) * page_size)
    ).mappings()
    return {
        "items": [dict(row) for row in rows],
        "page": page,
        "page_size": page_size,
        "total": total,
        "pages": max(1, math.ceil(total / page_size)),
    }


@dataclass(frozen=True)
class DocumentFile:
    path: Path
    file_name: str
    content_type: str


def document_file(ctx: AuthContext, kind: str, document_id: uuid.UUID) -> DocumentFile:
    reject_carrier(ctx)
    spec = KINDS.get(kind)
    if spec is None:
        raise NotFoundError(DOCUMENT_NOT_FOUND)
    row = db.session.get(spec.model, document_id)
    if (
        row is None
        or not ctx.can_access(READ, row.customer_id)
        or (spec.voidable and row.voided_at is not None)
    ):
        raise NotFoundError(DOCUMENT_NOT_FOUND)
    path = uploads.stored_file_path(spec.area, row.stored_name, "El archivo no está disponible.")
    return DocumentFile(path, row.file_name, row.content_type)
