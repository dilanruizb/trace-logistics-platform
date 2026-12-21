"""Audit reads: ``audit_log`` listing, detail, entity history and hash-chain verification.

``audit_log`` is written only by PostgreSQL triggers; nothing here writes to it. Every query is
parameterized and goes through the existing indexes (entity, customer+time, actor+time, event
type+time, time). Access: internal users with ``audit.read`` / ``audit.verify``; a role assigned to
specific customers only sees the rows of those customers (global rows need a global scope).
"""

from __future__ import annotations

import math
import uuid
from typing import Any

import sqlalchemy as sa

from app.core.errors import NotFoundError, ValidationError, field_error
from app.core.permissions import AuthContext
from app.core.schemas import like_pattern
from app.core.tenancy import apply_customer_filter, customer_scope, require_internal
from app.extensions import db
from app.modules.audit.models import AuditLog
from app.modules.customers.models import Customer
from app.modules.users.models import User

READ = "audit.read"
VERIFY = "audit.verify"

# Audited tables (``trg_audit_<table>``) with their Spanish label. The set is the one installed by
# migration 9d5e7f3a0b24; a table without label would fall back to its name.
ENTITY_TYPE_LABELS: dict[str, str] = {
    "approval_policies": "Políticas de aprobación",
    "carrier_contacts": "Contactos de transportista",
    "carrier_coverage": "Cobertura de transportista",
    "carrier_services": "Servicios de transportista",
    "carriers": "Transportistas",
    "customer_contacts": "Contactos de cliente",
    "customers": "Clientes",
    "delivery_attempt_items": "Ítems de intento de entrega",
    "delivery_attempts": "Intentos de entrega",
    "delivery_evidences": "Evidencias de entrega",
    "delivery_reschedules": "Reprogramaciones de entrega",
    "dispatch_documents": "Documentos de despacho",
    "dispatches": "Despachos",
    "incident_evidences": "Evidencias de incidencia",
    "incident_resolutions": "Resoluciones de incidencia",
    "incident_types": "Tipos de incidencia",
    "report_exports": "Exportaciones de reportes",
    "incidents": "Incidencias",
    "integration_endpoints": "Endpoints de integración",
    "inventory_movements": "Movimientos de inventario",
    "inventory_reservation_allocations": "Asignaciones de reserva",
    "inventory_reservations": "Reservas de inventario",
    "inventory_transfer_lines": "Líneas de transferencia",
    "inventory_transfers": "Transferencias de inventario",
    "locations": "Ubicaciones",
    "notification_preferences": "Preferencias de notificación",
    "operation_request_lines": "Líneas de solicitud",
    "operation_requests": "Solicitudes",
    "order_lines": "Líneas de pedido",
    "orders": "Pedidos",
    "picking_differences": "Diferencias de preparación",
    "picking_lines": "Líneas de preparación",
    "picking_orders": "Órdenes de preparación",
    "product_categories": "Categorías",
    "product_identifiers": "Identificadores de producto",
    "product_lots": "Lotes",
    "product_serials": "Series",
    "products": "Productos",
    "receipt_discrepancies": "Discrepancias de recepción",
    "receipt_evidences": "Evidencias de recepción",
    "receipt_line_serials": "Series recibidas",
    "receipt_lines": "Líneas de recepción",
    "receipt_order_lines": "Líneas de orden de recepción",
    "receipt_orders": "Órdenes de recepción",
    "receipts": "Recepciones",
    "request_approvals": "Aprobaciones de solicitud",
    "request_attachments": "Adjuntos de solicitud",
    "role_permissions": "Permisos de rol",
    "roles": "Roles",
    "shipment_items": "Ítems de envío",
    "shipment_packages": "Paquetes de envío",
    "shipments": "Envíos",
    "user_roles": "Roles de usuario",
    "users": "Usuarios",
    "warehouses": "Depósitos",
}


def list_entity_types(ctx: AuthContext) -> dict[str, Any]:
    require_internal(ctx)
    items = [
        {"entity_type": key, "label": label}
        for key, label in sorted(ENTITY_TYPE_LABELS.items(), key=lambda kv: kv[1].lower())
    ]
    return {"items": items}


# --------------------------------------------------------------------------------------------- #
# Serialization
# --------------------------------------------------------------------------------------------- #
def _full_name(first: str | None, last: str | None) -> str:
    return f"{first or ''} {last or ''}".strip()


def _event_dict(
    row: AuditLog,
    actor: tuple[str, str] | None,
    customer_name: str | None,
    *,
    detail: bool,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "audit_id": row.audit_id,
        "occurred_at": row.occurred_at,
        "entity_type": row.entity_type,
        "entity_id": row.entity_id,
        "operation": row.operation,
        "event_type": row.event_type,
        "customer_id": row.customer_id,
        "customer_name": customer_name,
        "actor_user_id": row.actor_user_id,
        "actor": (
            {"id": row.actor_user_id, "full_name": _full_name(*actor)}
            if actor is not None and row.actor_user_id is not None
            else None
        ),
        "actor_type": row.actor_type,
        "source": row.source,
        "request_id": row.request_id,
        "ip_address": row.ip_address,
        "status_from": row.status_from,
        "status_to": row.status_to,
        "redacted_columns": list(row.redacted_columns or []),
    }
    if detail:
        data["changes"] = row.changes
        data["prev_hash"] = row.prev_hash
        data["row_hash"] = row.row_hash
    return data


def _enriched_stmt(stmt: Any) -> Any:
    """Add the actor name and the customer name (LEFT JOIN, one row per audit row)."""
    return (
        stmt.add_columns(User.first_name, User.last_name, Customer.business_name)
        .outerjoin(User, User.id == AuditLog.actor_user_id)
        .outerjoin(Customer, Customer.id == AuditLog.customer_id)
    )


def _page(stmt: Any, count_stmt: Any, page: int, page_size: int, *, detail: bool) -> dict[str, Any]:
    total = int(db.session.scalar(count_stmt) or 0)
    rows = db.session.execute(stmt.limit(page_size).offset((page - 1) * page_size)).all()
    items = [
        _event_dict(
            row[0],
            (row[1], row[2]) if row[1] is not None or row[2] is not None else None,
            row[3],
            detail=detail,
        )
        for row in rows
    ]
    return {
        "items": items,
        "page": page,
        "page_size": page_size,
        "total": total,
        "pages": math.ceil(total / page_size) if total else 0,
    }


# --------------------------------------------------------------------------------------------- #
# Listing / detail / entity history
# --------------------------------------------------------------------------------------------- #
def _filters(ctx: AuthContext, args: dict[str, Any]) -> list[Any]:
    conditions: list[Any] = []
    if args.get("date_from") and args.get("date_to") and args["date_from"] >= args["date_to"]:
        raise ValidationError(
            "El rango de fechas es inválido.",
            code="invalid_date_range",
            details={"fields": field_error("date_to", "Debe ser posterior a date_from.")},
        )
    equality = (
        "entity_type",
        "entity_id",
        "event_type",
        "operation",
        "source",
        "request_id",
        "status_to",
        "customer_id",
    )
    for name in equality:
        if args.get(name) is not None:
            conditions.append(getattr(AuditLog, name) == args[name])
    if args.get("actor_id") is not None:
        conditions.append(AuditLog.actor_user_id == args["actor_id"])
    if args.get("date_from") is not None:
        conditions.append(AuditLog.occurred_at >= args["date_from"])
    if args.get("date_to") is not None:
        conditions.append(AuditLog.occurred_at < args["date_to"])
    if args.get("q"):
        pattern = like_pattern(args["q"])
        conditions.append(
            sa.or_(
                AuditLog.event_type.ilike(pattern, escape="\\"),
                AuditLog.entity_type.ilike(pattern, escape="\\"),
                AuditLog.request_id.ilike(pattern, escape="\\"),
                AuditLog.ip_address.ilike(pattern, escape="\\"),
                sa.cast(AuditLog.entity_id, sa.Text).ilike(pattern, escape="\\"),
            )
        )
    return conditions


def list_events(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    require_internal(ctx)
    conditions = _filters(ctx, args)
    base = apply_customer_filter(sa.select(AuditLog), AuditLog.customer_id, ctx, READ)
    stmt = _enriched_stmt(base.where(*conditions)).order_by(AuditLog.id.desc())
    count_stmt = apply_customer_filter(
        sa.select(sa.func.count()).select_from(AuditLog), AuditLog.customer_id, ctx, READ
    ).where(*conditions)
    return _page(stmt, count_stmt, args["page"], args["page_size"], detail=False)


def get_event(ctx: AuthContext, audit_id: uuid.UUID) -> dict[str, Any]:
    require_internal(ctx)
    stmt = _enriched_stmt(
        apply_customer_filter(sa.select(AuditLog), AuditLog.customer_id, ctx, READ).where(
            AuditLog.audit_id == audit_id
        )
    )
    row = db.session.execute(stmt).first()
    if row is None:
        raise NotFoundError("El evento de auditoría no existe.")
    actor = (row[1], row[2]) if row[1] is not None or row[2] is not None else None
    return _event_dict(row[0], actor, row[3], detail=True)


def entity_history(
    ctx: AuthContext, entity_type: str, entity_id: uuid.UUID, args: dict[str, Any]
) -> dict[str, Any]:
    """Chronological history (oldest first, by ``id``) of one entity, with diffs and hashes."""
    require_internal(ctx)
    if entity_type not in ENTITY_TYPE_LABELS:
        raise ValidationError(
            "Tipo de entidad no auditado.",
            code="invalid_entity_type",
            details={"fields": field_error("entity_type", "Tipo de entidad no auditado.")},
        )
    where = (AuditLog.entity_type == entity_type, AuditLog.entity_id == entity_id)
    base = apply_customer_filter(sa.select(AuditLog), AuditLog.customer_id, ctx, READ)
    stmt = _enriched_stmt(base.where(*where)).order_by(AuditLog.id)
    count_stmt = apply_customer_filter(
        sa.select(sa.func.count()).select_from(AuditLog), AuditLog.customer_id, ctx, READ
    ).where(*where)
    return _page(stmt, count_stmt, args["page"], args["page_size"], detail=True)


# --------------------------------------------------------------------------------------------- #
# Integrity (hash chain), computed by PostgreSQL itself
# --------------------------------------------------------------------------------------------- #
_VERIFY_SQL = """
WITH cand AS (
    SELECT a.id
    FROM audit_log a
    WHERE {where}
    ORDER BY a.id DESC
    LIMIT :limit
), chk AS (
    SELECT a.id, a.audit_id, a.row_hash, a.prev_hash,
           trace_audit_row_hash(a) AS calc_hash,
           (SELECT b.row_hash
              FROM audit_log b
             WHERE b.entity_type = a.entity_type
               AND b.entity_id = a.entity_id
               AND b.id < a.id
             ORDER BY b.id DESC
             LIMIT 1) AS expected_prev
    FROM audit_log a
    JOIN cand c ON c.id = a.id
)
SELECT (SELECT count(*) FROM chk) AS checked,
       broken.audit_id, broken.reason
FROM (SELECT 1) one
LEFT JOIN LATERAL (
    SELECT audit_id,
           CASE WHEN row_hash <> calc_hash THEN 'row_hash_mismatch'
                ELSE 'prev_hash_mismatch' END AS reason
    FROM chk
    WHERE row_hash <> calc_hash OR prev_hash IS DISTINCT FROM expected_prev
    ORDER BY id
    LIMIT 1
) broken ON true
"""


def verify_chain(
    *,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    last: int = 1000,
    customer_ids: set[uuid.UUID] | None = None,
) -> dict[str, Any]:
    """Recompute ``row_hash`` with ``trace_audit_row_hash`` and compare ``prev_hash`` with the
    ``row_hash`` of the previous row of the same entity (the first one must have NULL).

    ``entity_*``: the whole history of that entity (capped at ``last`` newest rows);
    otherwise the ``last`` newest rows of the table. ``customer_ids``: restrict to those customers
    (``None`` = no restriction). Detects altered content (``row_hash_mismatch``) and deleted,
    inserted or reordered rows (``prev_hash_mismatch``). Truncating the *tail* of a chain leaves
    a valid shorter chain: it is prevented by the append-only trigger, not detectable here."""
    clauses = ["true"]
    params: dict[str, Any] = {"limit": last}
    bind: list[Any] = []
    if entity_type is not None and entity_id is not None:
        clauses.append("a.entity_type = :entity_type AND a.entity_id = :entity_id")
        params.update(entity_type=entity_type, entity_id=entity_id)
    if customer_ids is not None:
        if not customer_ids:
            return {"checked": 0, "ok": True, "first_broken": None}
        clauses.append("a.customer_id IN :customer_ids")
        bind.append(sa.bindparam("customer_ids", value=list(customer_ids), expanding=True))
    statement = sa.text(_VERIFY_SQL.format(where=" AND ".join(clauses)))
    if bind:
        statement = statement.bindparams(*bind)
    row = db.session.execute(statement, params).one()
    checked = int(row.checked or 0)
    broken = None
    if row.audit_id is not None:
        broken = {"audit_id": row.audit_id, "reason": row.reason}
    return {"checked": checked, "ok": broken is None, "first_broken": broken}


def integrity(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    require_internal(ctx)
    scope = customer_scope(ctx, VERIFY)
    return verify_chain(
        entity_type=args.get("entity_type"),
        entity_id=args.get("entity_id"),
        last=args["last"],
        customer_ids=scope,
    )
