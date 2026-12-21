"""Notifications: recipient resolution, fan-out of outbox events, inbox and preferences.

Recipient rule (backend, never the frontend): an event of customer X reaches only (a) internal
users holding the read permission of the event's domain with a scope that covers X and (b) users
of X holding that permission. Never another customer. Events without a customer reach only
internal users with a global scope. Carrier users are never recipients.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.errors import NotFoundError
from app.core.permissions import AuthContext, build_scopes
from app.core.schemas import paginate
from app.extensions import db
from app.modules.customers.models import Customer
from app.modules.notifications.models import (
    EVENT_TYPES,
    NOTIFICATION_CHANNELS,
    Notification,
    NotificationDelivery,
    NotificationOutbox,
    NotificationPreference,
)
from app.modules.users.models import Permission, Role, RolePermission, User, UserRole

READ = "notifications.read"
NOTIFICATION_NOT_FOUND = "La notificación no existe."

# Read permission of the domain of each event (who may know about it).
DOMAIN_PERMISSION: dict[str, str] = {
    "receipt.confirmed": "receipts.read",
    "receipt.discrepancy": "receipts.read",
    "order.approved": "orders.read",
    "order.rejected": "orders.read",
    "order.picked": "orders.read",
    "shipment.dispatched": "shipments.read",
    "shipment.status_changed": "shipments.read",
    "delivery.recorded": "deliveries.read",
    "incident.opened": "incidents.read",
    "incident.resolved": "incidents.read",
}
DEFAULT_ENABLED = {"in_app": True, "email": False}

_TITLES: dict[str, tuple[str, str]] = {
    "receipt.confirmed": ("Recepción confirmada", "Se confirmó la recepción {number}."),
    "receipt.discrepancy": (
        "Discrepancia en recepción",
        "La recepción {number} registró discrepancias; revise las incidencias.",
    ),
    "order.approved": ("Solicitud aprobada", "La solicitud {number} fue aprobada."),
    "order.rejected": ("Solicitud rechazada", "La solicitud {number} fue rechazada."),
    "order.picked": ("Pedido preparado", "La preparación {number} se completó."),
    "shipment.dispatched": ("Envío despachado", "El envío {number} salió del depósito."),
    "shipment.status_changed": (
        "Cambio de estado del envío",
        "El envío {number} pasó a {status}.",
    ),
    "delivery.recorded": ("Entrega registrada", "Se registró la entrega {number} ({result})."),
    "incident.opened": ("Incidencia abierta", "Se abrió la incidencia {number}."),
    "incident.resolved": ("Incidencia resuelta", "Se resolvió la incidencia {number}."),
}


class _Safe(dict):
    def __missing__(self, key: str) -> str:
        return "-"


def render(event_type: str, payload: dict[str, Any]) -> tuple[str, str]:
    """Title and body from the event type and its minimal payload (no third-party free text)."""
    title, body = _TITLES.get(event_type, (event_type, ""))
    safe = _Safe({k: v for k, v in (payload or {}).items() if isinstance(v, str | int | float)})
    return title, body.format_map(safe)


@dataclass(frozen=True)
class Recipient:
    user_id: uuid.UUID
    email: str


def recipients_for(event_type: str, customer_id: uuid.UUID | None) -> list[Recipient]:
    domain = DOMAIN_PERMISSION.get(event_type)
    if domain is None:
        return []
    stmt = (
        sa.select(User.id, User.email, User.customer_id)
        .outerjoin(Customer, Customer.id == User.customer_id)
        .where(User.is_active.is_(True), User.carrier_id.is_(None))
        .where(sa.or_(User.customer_id.is_(None), Customer.is_active.is_(True)))
    )
    if customer_id is None:
        stmt = stmt.where(User.customer_id.is_(None))
    else:
        stmt = stmt.where(sa.or_(User.customer_id.is_(None), User.customer_id == customer_id))
    candidates = db.session.execute(stmt).all()
    if not candidates:
        return []
    ids = [row.id for row in candidates]
    rows = db.session.execute(
        sa.select(UserRole.user_id, UserRole.customer_id, Permission.code)
        .join(Role, Role.id == UserRole.role_id)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(
            UserRole.user_id.in_(ids),
            Role.is_active.is_(True),
            Permission.code.in_([domain, READ]),
        )
    ).all()
    by_user: dict[uuid.UUID, list[tuple[uuid.UUID | None, list[str]]]] = {}
    for user_id, assignment_customer, code in rows:
        by_user.setdefault(user_id, []).append((assignment_customer, [code]))
    result: list[Recipient] = []
    for row in candidates:
        scopes = build_scopes(by_user.get(row.id, []), row.customer_id)
        has_inbox = scopes.get(READ) is not None
        scope = scopes.get(domain)
        if not has_inbox or scope is None:
            continue
        allowed = scope is not None and (
            not isinstance(scope, frozenset) or (customer_id is not None and customer_id in scope)
        )
        if allowed:
            result.append(Recipient(row.id, row.email))
    return result


def _preferences(user_ids: list[uuid.UUID], event_type: str) -> dict[tuple[uuid.UUID, str], bool]:
    rows = db.session.execute(
        sa.select(
            NotificationPreference.user_id,
            NotificationPreference.channel,
            NotificationPreference.enabled,
        ).where(
            NotificationPreference.user_id.in_(user_ids),
            NotificationPreference.event_type == event_type,
        )
    ).all()
    return {(user_id, channel): enabled for user_id, channel, enabled in rows}


def fan_out(outbox: NotificationOutbox) -> int:
    """Create notifications and deliveries for one outbox event (caller's transaction)."""
    recipients = recipients_for(outbox.event_type, outbox.customer_id)
    if not recipients:
        return 0
    prefs = _preferences([r.user_id for r in recipients], outbox.event_type)
    title, body = render(outbox.event_type, outbox.payload)
    created = 0
    for recipient in recipients:
        in_app = prefs.get((recipient.user_id, "in_app"), DEFAULT_ENABLED["in_app"])
        email = prefs.get((recipient.user_id, "email"), DEFAULT_ENABLED["email"])
        if not (in_app or email):
            continue
        notification = Notification(
            id=uuid.uuid4(),
            user_id=recipient.user_id,
            customer_id=outbox.customer_id,
            event_type=outbox.event_type,
            title=title,
            body=body,
            entity_type=outbox.entity_type,
            entity_id=outbox.entity_id,
        )
        db.session.add(notification)
        db.session.flush()
        db.session.add(
            NotificationDelivery(
                id=uuid.uuid4(),
                notification_id=notification.id,
                channel="in_app",
                status="SENT" if in_app else "SKIPPED",
                attempts=1 if in_app else 0,
                next_attempt_at=None,
                last_error=None if in_app else "Canal in_app deshabilitado por el usuario.",
                sent_at=sa.func.now() if in_app else None,
            )
        )
        if email:
            db.session.add(
                NotificationDelivery(
                    id=uuid.uuid4(), notification_id=notification.id, channel="email"
                )
            )
        created += 1
    db.session.flush()
    return created


# --------------------------------------------------------------------------- inbox
def _inbox(ctx: AuthContext) -> Any:
    """Own notifications visible in the inbox (in_app delivery enabled)."""
    return (
        sa.select(Notification)
        .join(
            NotificationDelivery,
            sa.and_(
                NotificationDelivery.notification_id == Notification.id,
                NotificationDelivery.channel == "in_app",
                NotificationDelivery.status == "SENT",
            ),
        )
        .where(Notification.user_id == ctx.user_id)
    )


def list_notifications(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    stmt = _inbox(ctx)
    if args.get("unread_only"):
        stmt = stmt.where(Notification.read_at.is_(None))
    if args.get("event_type"):
        stmt = stmt.where(Notification.event_type == args["event_type"])
    stmt = stmt.order_by(Notification.created_at.desc(), Notification.id.desc())
    return paginate(stmt, args["page"], args["page_size"])


def unread_count(ctx: AuthContext) -> dict[str, int]:
    stmt = _inbox(ctx).where(Notification.read_at.is_(None)).with_only_columns(sa.func.count())
    return {"unread": int(db.session.scalar(stmt) or 0)}


def mark_read(ctx: AuthContext, notification_id: uuid.UUID) -> Notification:
    notification = db.session.scalar(
        sa.select(Notification)
        .where(Notification.id == notification_id, Notification.user_id == ctx.user_id)
        .with_for_update()
    )
    if notification is None:
        raise NotFoundError(NOTIFICATION_NOT_FOUND)
    if notification.read_at is None:
        notification.read_at = sa.func.now()
        db.session.commit()
    return db.session.get(Notification, notification_id, populate_existing=True)  # type: ignore[return-value]


def mark_all_read(ctx: AuthContext) -> dict[str, int]:
    result = db.session.execute(
        sa.update(Notification)
        .where(Notification.user_id == ctx.user_id, Notification.read_at.is_(None))
        .values(read_at=sa.func.now())
    )
    db.session.commit()
    return {"updated": int(result.rowcount or 0)}


# --------------------------------------------------------------------------- preferences
def preferences_view(ctx: AuthContext) -> dict[str, Any]:
    from app.modules.notifications.channels import get_email_channel

    stored = {
        (row.event_type, row.channel): row.enabled
        for row in db.session.scalars(
            sa.select(NotificationPreference).where(NotificationPreference.user_id == ctx.user_id)
        )
    }
    items = [
        {
            "event_type": event_type,
            "channel": channel,
            "enabled": stored.get((event_type, channel), DEFAULT_ENABLED[channel]),
            "is_default": (event_type, channel) not in stored,
        }
        for event_type in EVENT_TYPES
        for channel in NOTIFICATION_CHANNELS
    ]
    return {"items": items, "email_available": get_email_channel().configured}


def update_preferences(ctx: AuthContext, data: dict[str, Any]) -> dict[str, Any]:
    for item in data["items"]:
        stmt = pg_insert(NotificationPreference).values(
            id=uuid.uuid4(),
            user_id=ctx.user_id,
            event_type=item["event_type"],
            channel=item["channel"],
            enabled=item["enabled"],
        )
        db.session.execute(
            stmt.on_conflict_do_update(
                constraint="uq_notification_preferences_user_event_channel",
                set_={"enabled": stmt.excluded.enabled, "updated_at": sa.func.now()},
            )
        )
    db.session.commit()
    return preferences_view(ctx)
