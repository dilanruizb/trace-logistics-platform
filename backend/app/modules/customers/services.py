"""Customer rules: tenant isolation on every query, global scope to create, audit."""

from __future__ import annotations

import uuid
from typing import Any

import sqlalchemy as sa

from app.core.errors import ConflictError, ForbiddenError, NotFoundError, register_constraint_error
from app.core.events import EventStore
from app.core.permissions import AuthContext
from app.core.schemas import like_pattern, paginate
from app.core.tenancy import apply_customer_filter, scope_violation
from app.extensions import db
from app.modules.auth.services import REVOKE_CUSTOMER_DISABLED, revoke_user_sessions
from app.modules.customers.models import Customer, CustomerContact
from app.modules.users.models import User

CUSTOMER_NOT_FOUND = "El cliente no existe."

EVENT_CUSTOMER_CREATED = "customer.created"
EVENT_CUSTOMER_UPDATED = "customer.updated"
EVENT_CUSTOMER_DISABLED = "customer.disabled"
EVENT_CUSTOMER_ENABLED = "customer.enabled"
EVENT_CONTACT_CREATED = "customer_contact.created"
EVENT_CONTACT_UPDATED = "customer_contact.updated"

CONTACT_NOT_FOUND = "El contacto no existe."

UPDATABLE_FIELDS = (
    "business_name",
    "trade_name",
    "email",
    "phone",
    "address",
    "city",
    "province",
    "country_code",
    "notes",
)
CONTACT_FIELDS = ("full_name", "position", "email", "phone", "is_primary", "is_active", "notes")

register_constraint_error(
    "uq_customers_tax_identifier",
    409,
    "tax_identifier_already_exists",
    "Ya existe un cliente con ese identificador fiscal.",
    field="tax_identifier",
)
register_constraint_error(
    "uq_customer_contacts_primary",
    409,
    "primary_contact_conflict",
    "El cliente ya tiene un contacto principal.",
    field="is_primary",
)
register_constraint_error(
    "ck_customers_business_name_not_blank",
    422,
    "validation_error",
    "La razón social no puede estar vacía.",
    field="business_name",
)
register_constraint_error(
    "ck_customers_tax_identifier_not_blank",
    422,
    "validation_error",
    "El identificador fiscal no puede estar vacío.",
    field="tax_identifier",
)


def list_customers(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    stmt = apply_customer_filter(sa.select(Customer), Customer.id, ctx, "customers.read")
    if args.get("is_active") is not None:
        stmt = stmt.where(Customer.is_active.is_(args["is_active"]))
    if args.get("q"):
        pattern = like_pattern(args["q"])
        stmt = stmt.where(
            sa.or_(
                Customer.business_name.ilike(pattern, escape="\\"),
                Customer.trade_name.ilike(pattern, escape="\\"),
                Customer.tax_identifier.ilike(pattern, escape="\\"),
            )
        )
    stmt = stmt.order_by(Customer.business_name, Customer.id)
    return paginate(stmt, args["page"], args["page_size"])


def get_customer(ctx: AuthContext, customer_id: uuid.UUID) -> Customer:
    customer = None
    if ctx.can_access("customers.read", customer_id):
        customer = db.session.get(Customer, customer_id)
    if customer is None:
        raise NotFoundError(CUSTOMER_NOT_FOUND)
    return customer


def _load_for(ctx: AuthContext, permission: str, customer_id: uuid.UUID) -> Customer:
    if not ctx.can_access(permission, customer_id):
        if not ctx.can_access("customers.read", customer_id):
            raise NotFoundError(CUSTOMER_NOT_FOUND)
        raise scope_violation()
    customer = db.session.scalar(
        sa.select(Customer)
        .where(Customer.id == customer_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if customer is None:
        raise NotFoundError(CUSTOMER_NOT_FOUND)
    return customer


def _tax_id_taken(tax_identifier: str) -> bool:
    return (
        db.session.scalar(sa.select(Customer.id).where(Customer.tax_identifier == tax_identifier))
        is not None
    )


def create_customer(ctx: AuthContext, data: dict[str, Any]) -> Customer:
    if not (ctx.is_internal and ctx.has_global("customers.create")):
        raise ForbiddenError("Dar de alta clientes requiere alcance global.")
    if _tax_id_taken(data["tax_identifier"]):
        raise ConflictError(
            "Ya existe un cliente con ese identificador fiscal.",
            code="tax_identifier_already_exists",
        )
    customer = Customer(
        id=uuid.uuid4(),
        business_name=data["business_name"],
        tax_identifier=data["tax_identifier"],
        email=data.get("email"),
        phone=data.get("phone"),
        address=data.get("address"),
        trade_name=data.get("trade_name"),
        city=data.get("city"),
        province=data.get("province"),
        country_code=data.get("country_code", "AR"),
        notes=data.get("notes"),
        is_active=True,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    db.session.add(customer)
    db.session.commit()
    EventStore.record(
        EVENT_CUSTOMER_CREATED,
        actor_user_id=ctx.user_id,
        customer_id=customer.id,
        payload={
            "business_name": customer.business_name,
            "tax_identifier": customer.tax_identifier,
        },
    )
    return customer


def update_customer(ctx: AuthContext, customer_id: uuid.UUID, data: dict[str, Any]) -> Customer:
    customer = _load_for(ctx, "customers.update", customer_id)
    changes: dict[str, Any] = {}
    for field in UPDATABLE_FIELDS:
        if field in data and getattr(customer, field) != data[field]:
            changes[field] = data[field]
            setattr(customer, field, data[field])
    if changes:
        customer.updated_by_id = ctx.user_id
        db.session.commit()
        EventStore.record(
            EVENT_CUSTOMER_UPDATED,
            actor_user_id=ctx.user_id,
            customer_id=customer.id,
            payload={"changes": changes},
        )
    else:
        db.session.rollback()
    return db.session.get(Customer, customer_id)  # type: ignore[return-value]


def set_customer_active(ctx: AuthContext, customer_id: uuid.UUID, active: bool) -> Customer:
    customer = _load_for(ctx, "customers.disable", customer_id)
    if not active and ctx.owner_customer_id == customer.id:
        raise ConflictError(
            "No puede desactivar el cliente al que pertenece.", code="cannot_disable_own_customer"
        )
    if customer.is_active != active:
        customer.is_active = active
        customer.updated_by_id = ctx.user_id
        revoked = 0
        if not active:
            # External users of a disabled customer lose access immediately.
            external_ids = list(
                db.session.scalars(sa.select(User.id).where(User.customer_id == customer.id))
            )
            revoked = revoke_user_sessions(external_ids, REVOKE_CUSTOMER_DISABLED)
        db.session.commit()
        EventStore.record(
            EVENT_CUSTOMER_ENABLED if active else EVENT_CUSTOMER_DISABLED,
            actor_user_id=ctx.user_id,
            customer_id=customer.id,
            payload={"revoked_sessions": revoked},
        )
    else:
        db.session.rollback()
    return db.session.get(Customer, customer_id)  # type: ignore[return-value]


# --------------------------------------------------------------------------- contacts
def list_contacts(
    ctx: AuthContext, customer_id: uuid.UUID, args: dict[str, Any]
) -> list[CustomerContact]:
    get_customer(ctx, customer_id)  # 404 outside the scope
    stmt = sa.select(CustomerContact).where(CustomerContact.customer_id == customer_id)
    if args.get("is_active") is not None:
        stmt = stmt.where(CustomerContact.is_active.is_(args["is_active"]))
    stmt = stmt.order_by(
        CustomerContact.is_primary.desc(), CustomerContact.full_name, CustomerContact.id
    )
    return list(db.session.scalars(stmt).unique())


def _clear_primary(customer_id: uuid.UUID, keep: uuid.UUID | None) -> None:
    stmt = sa.update(CustomerContact).where(
        CustomerContact.customer_id == customer_id, CustomerContact.is_primary.is_(True)
    )
    if keep is not None:
        stmt = stmt.where(CustomerContact.id != keep)
    db.session.execute(stmt.values(is_primary=False))


def create_contact(
    ctx: AuthContext, customer_id: uuid.UUID, data: dict[str, Any]
) -> CustomerContact:
    customer = _load_for(ctx, "customers.update", customer_id)  # locks the customer row
    contact = CustomerContact(
        id=uuid.uuid4(),
        customer_id=customer.id,
        full_name=data["full_name"],
        position=data.get("position"),
        email=data.get("email"),
        phone=data.get("phone"),
        is_primary=bool(data.get("is_primary", False)),
        notes=data.get("notes"),
        is_active=True,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    if contact.is_primary:
        _clear_primary(customer.id, None)
    db.session.add(contact)
    db.session.commit()
    EventStore.record(
        EVENT_CONTACT_CREATED,
        actor_user_id=ctx.user_id,
        customer_id=customer_id,
        payload={"contact_id": contact.id, "full_name": contact.full_name},
    )
    return db.session.get(CustomerContact, contact.id)  # type: ignore[return-value]


def update_contact(
    ctx: AuthContext, customer_id: uuid.UUID, contact_id: uuid.UUID, data: dict[str, Any]
) -> CustomerContact:
    _load_for(ctx, "customers.update", customer_id)  # locks the customer row
    contact = db.session.scalar(
        sa.select(CustomerContact).where(
            CustomerContact.id == contact_id, CustomerContact.customer_id == customer_id
        )
    )
    if contact is None:
        raise NotFoundError(CONTACT_NOT_FOUND)
    if data.get("is_active") is False and "is_primary" not in data:
        data = {**data, "is_primary": False}  # an inactive contact cannot stay primary
    if data.get("is_primary") and data.get("is_active", contact.is_active) is False:
        raise ConflictError(
            "Un contacto inactivo no puede ser el principal.", code="inactive_primary_contact"
        )
    changes: dict[str, Any] = {}
    for field in CONTACT_FIELDS:
        if field in data and getattr(contact, field) != data[field]:
            changes[field] = data[field]
    if changes:
        if changes.get("is_primary"):
            _clear_primary(customer_id, contact.id)
        for field, value in changes.items():
            setattr(contact, field, value)
        contact.updated_by_id = ctx.user_id
        db.session.commit()
        EventStore.record(
            EVENT_CONTACT_UPDATED,
            actor_user_id=ctx.user_id,
            customer_id=customer_id,
            payload={"contact_id": contact_id, "changes": changes},
        )
    else:
        db.session.rollback()
    return db.session.get(CustomerContact, contact_id)  # type: ignore[return-value]
