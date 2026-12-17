"""Carriers (Etapa 6): transport companies, their services, contacts and coverage.

- Carriers are never deleted, only deactivated (``is_active``); the code is immutable. Disabling is
  refused while the carrier holds shipments on the road (409 ``carrier_has_active_shipments``).
- Services are never deleted either (``is_active``); contacts are "removed" by deactivating them
  (one primary contact at most); the coverage list is replaced as a whole.
- Everything is internal-only (``carriers.read`` / ``carriers.manage``). Writers lock the carrier
  row ``FOR UPDATE``; readers that must not race with a deactivation (shipments, dispatches) take it
  ``FOR SHARE`` (``lock_carrier_for_use``).
"""

from __future__ import annotations

import unicodedata
import uuid
from typing import Any

import sqlalchemy as sa

from app.core.errors import (
    ConflictError,
    NotFoundError,
    ValidationError,
    field_error,
    register_constraint_error,
)
from app.core.events import EventStore
from app.core.permissions import AuthContext
from app.core.schemas import like_pattern, paginate
from app.core.tenancy import require_internal
from app.extensions import db
from app.modules.carriers.models import (
    Carrier,
    CarrierContact,
    CarrierCoverage,
    CarrierService,
)
from app.modules.shipments.models import Shipment
from app.modules.users.models import User

READ = "carriers.read"
MANAGE = "carriers.manage"

CARRIER_NOT_FOUND = "El transportista no existe."
SERVICE_NOT_FOUND = "El servicio no existe."
CONTACT_NOT_FOUND = "El contacto no existe."
INTERNAL_ONLY = "Solo los usuarios internos operan transportistas."
ON_THE_ROAD = ("DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY")

EVENT_CARRIER_CREATED = "carrier.created"
EVENT_CARRIER_UPDATED = "carrier.updated"
EVENT_CARRIER_DISABLED = "carrier.disabled"
EVENT_CARRIER_ENABLED = "carrier.enabled"
EVENT_SERVICE_CREATED = "carrier.service_created"
EVENT_SERVICE_UPDATED = "carrier.service_updated"
EVENT_CONTACT_CREATED = "carrier.contact_created"
EVENT_CONTACT_UPDATED = "carrier.contact_updated"
EVENT_CONTACT_REMOVED = "carrier.contact_removed"
EVENT_COVERAGE_REPLACED = "carrier.coverage_replaced"

CARRIER_FIELDS = (
    "name",
    "trade_name",
    "tax_id",
    "email",
    "phone",
    "address",
    "city",
    "province",
    "country_code",
    "website",
    "notes",
    "integration_type",
    "tracking_url_template",
)
SERVICE_FIELDS = ("code", "name", "service_type", "max_weight_kg", "max_packages", "is_active")
CONTACT_FIELDS = ("name", "role", "email", "phone", "is_primary")

register_constraint_error(
    "uq_carriers_code",
    409,
    "carrier_code_already_exists",
    "Ya existe un transportista con ese código.",
    field="code",
)
register_constraint_error(
    "uq_carrier_services_carrier_code",
    409,
    "carrier_service_code_already_exists",
    "El transportista ya tiene un servicio con ese código.",
    field="code",
)
register_constraint_error(
    "uq_carrier_contacts_primary",
    409,
    "primary_contact_conflict",
    "El transportista ya tiene un contacto principal.",
    field="is_primary",
)
for _constraint, _field, _message in (
    ("ck_carriers_tracking_url_placeholder", "tracking_url_template", "Debe contener {tracking}."),
    ("ck_carriers_name_not_blank", "name", "El nombre no puede estar vacío."),
    ("ck_carrier_services_max_weight_positive", "max_weight_kg", "Debe ser mayor que cero."),
    ("ck_carrier_services_max_packages_positive", "max_packages", "Debe ser mayor que cero."),
    ("ck_carrier_coverage_postal_range_coherent", "coverage", "Rango postal incoherente."),
):
    register_constraint_error(_constraint, 422, "validation_error", _message, field=_field)
register_constraint_error(
    "fk_carrier_coverage_service_carrier",
    422,
    "validation_error",
    "El servicio no pertenece al transportista.",
    field="coverage",
)


# =========================================================================== helpers
def _record(event_type: str, ctx: AuthContext, payload: dict[str, Any]) -> None:
    EventStore.record(event_type, actor_user_id=ctx.user_id, payload=payload)


def _require_read(ctx: AuthContext) -> None:
    require_internal(ctx, INTERNAL_ONLY)


def normalize_text(value: str | None) -> str:
    """Lower-case text without accents, for province comparisons."""
    text = unicodedata.normalize("NFKD", (value or "").strip().casefold())
    return "".join(char for char in text if not unicodedata.combining(char))


def _decorate(carriers: list[Carrier]) -> list[Carrier]:
    counts: dict[uuid.UUID, int] = {}
    if carriers:
        counts = dict(
            db.session.execute(  # type: ignore[arg-type]
                sa.select(User.carrier_id, sa.func.count(User.id))
                .where(User.carrier_id.in_([carrier.id for carrier in carriers]))
                .group_by(User.carrier_id)
            ).all()
        )
    for carrier in carriers:
        carrier.users_count = counts.get(carrier.id, 0)
    return carriers


def get_carrier_row(carrier_id: uuid.UUID) -> Carrier:
    carrier = db.session.get(Carrier, carrier_id)
    if carrier is None:
        raise NotFoundError(CARRIER_NOT_FOUND)
    return carrier


def _lock_carrier(carrier_id: uuid.UUID) -> Carrier:
    carrier = db.session.scalar(
        sa.select(Carrier)
        .where(Carrier.id == carrier_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if carrier is None:
        raise NotFoundError(CARRIER_NOT_FOUND)
    db.session.expire(carrier, ["services", "contacts", "coverage"])
    return carrier


def lock_carrier_for_use(
    carrier_id: uuid.UUID, field: str = "carrier_id", *, require_active: bool = True
) -> Carrier:
    """Share-lock a carrier referenced by a shipment or dispatch (422 unknown, 409 inactive).

    Serializes with ``disable`` (which locks it ``FOR UPDATE`` and then counts the shipments)."""
    carrier = db.session.scalar(
        sa.select(Carrier)
        .where(Carrier.id == carrier_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    if carrier is None:
        raise ValidationError(CARRIER_NOT_FOUND, details=field_error(field, CARRIER_NOT_FOUND))
    if require_active and not carrier.is_active:
        message = "El transportista está inactivo."
        raise ConflictError(message, code="carrier_inactive", details=field_error(field, message))
    return carrier


def service_of(
    carrier: Carrier, service_id: uuid.UUID, field: str = "carrier_service_id"
) -> CarrierService:
    """Active service of ``carrier`` (422 if it belongs to another carrier, 409 if inactive)."""
    service = db.session.get(CarrierService, service_id)
    if service is None or service.carrier_id != carrier.id:
        message = "El servicio no pertenece al transportista."
        raise ValidationError(message, details=field_error(field, message))
    if not service.is_active:
        message = "El servicio está inactivo."
        raise ConflictError(
            message, code="carrier_service_inactive", details=field_error(field, message)
        )
    return service


# --------------------------------------------------------------------------- coverage
def _postal_key(code: str) -> tuple[int, str]:
    return (0, f"{int(code):012d}") if code.isdigit() else (1, code)


def coverage_matches(
    carrier: Carrier,
    *,
    country_code: str | None,
    province: str | None,
    postal_code: str | None,
    service_id: uuid.UUID | None,
) -> list[CarrierCoverage]:
    """Coverage rows that include the destination. A row without province covers the country; one
    without postal range covers every postal code; one without service covers every service."""
    country = (country_code or "AR").upper()
    wanted_province = normalize_text(province)
    postal = (postal_code or "").strip().upper()
    matches = []
    for row in carrier.coverage:
        if row.country_code != country:
            continue
        if row.province is not None and normalize_text(row.province) != wanted_province:
            continue
        if row.postal_code_from is not None:
            if not postal:
                continue
            if not (
                _postal_key(row.postal_code_from) <= _postal_key(postal)
                and _postal_key(postal) <= _postal_key(row.postal_code_to or "")
            ):
                continue
        if service_id is not None and row.service_id not in (None, service_id):
            continue
        matches.append(row)
    return matches


def ensure_covers(
    carrier: Carrier, destination: dict[str, Any] | None, service_id: uuid.UUID | None
) -> None:
    """409 ``destination_not_covered`` unless the carrier covers the destination for the service."""
    destination = destination or {}
    matches = coverage_matches(
        carrier,
        country_code=destination.get("country_code"),
        province=destination.get("province"),
        postal_code=destination.get("postal_code"),
        service_id=service_id,
    )
    if not matches:
        raise ConflictError(
            "El transportista no cubre el destino indicado.",
            code="destination_not_covered",
            details={
                "carrier_id": str(carrier.id),
                "country_code": destination.get("country_code") or "AR",
                "province": destination.get("province"),
                "postal_code": destination.get("postal_code"),
            },
        )


# =========================================================================== reads
def list_carriers(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    _require_read(ctx)
    c = Carrier
    stmt = sa.select(c)
    if args.get("is_active") is not None:
        stmt = stmt.where(c.is_active.is_(args["is_active"]))
    if args.get("q"):
        pattern = like_pattern(args["q"])
        stmt = stmt.where(
            sa.or_(
                c.code.ilike(pattern, escape="\\"),
                c.name.ilike(pattern, escape="\\"),
                c.trade_name.ilike(pattern, escape="\\"),
                c.tax_id.ilike(pattern, escape="\\"),
            )
        )
    if args.get("province"):
        pattern = like_pattern(args["province"])
        in_coverage = sa.exists().where(
            CarrierCoverage.carrier_id == c.id,
            CarrierCoverage.province.ilike(pattern, escape="\\"),
        )
        stmt = stmt.where(sa.or_(c.province.ilike(pattern, escape="\\"), in_coverage))
    stmt = stmt.order_by(c.name, c.code, c.id)
    page = paginate(stmt, args["page"], args["page_size"])
    _decorate(page["items"])
    return page


def get_carrier(ctx: AuthContext, carrier_id: uuid.UUID) -> Carrier:
    _require_read(ctx)
    return _decorate([get_carrier_row(carrier_id)])[0]


def check_coverage(ctx: AuthContext, carrier_id: uuid.UUID, args: dict[str, Any]) -> dict[str, Any]:
    _require_read(ctx)
    carrier = get_carrier_row(carrier_id)
    service_id = args.get("service_id")
    if service_id is not None:
        service = db.session.get(CarrierService, service_id)
        if service is None or service.carrier_id != carrier.id:
            message = "El servicio no pertenece al transportista."
            raise ValidationError(message, details=field_error("service_id", message))
    matches = coverage_matches(
        carrier,
        country_code=args.get("country_code"),
        province=args.get("province"),
        postal_code=args.get("postal_code"),
        service_id=service_id,
    )
    return {"covered": bool(matches), "matches": matches}


# =========================================================================== carriers: writes
def create_carrier(ctx: AuthContext, data: dict[str, Any]) -> Carrier:
    require_internal(ctx, INTERNAL_ONLY)
    code = data["code"].upper()
    if db.session.scalar(sa.select(Carrier.id).where(Carrier.code == code)) is not None:
        raise ConflictError(
            "Ya existe un transportista con ese código.",
            code="carrier_code_already_exists",
            details=field_error("code", "Ya existe un transportista con ese código."),
        )
    carrier = Carrier(
        id=uuid.uuid4(),
        code=code,
        name=data["name"],
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
        **{field: data[field] for field in CARRIER_FIELDS if field in data and field != "name"},
    )
    if carrier.country_code is None:
        carrier.country_code = "AR"
    if carrier.integration_type is None:
        carrier.integration_type = "MANUAL"
    db.session.add(carrier)
    db.session.commit()
    _record(
        EVENT_CARRIER_CREATED,
        ctx,
        {"carrier_id": carrier.id, "code": code, "integration_type": carrier.integration_type},
    )
    return get_carrier(ctx, carrier.id)


def update_carrier(ctx: AuthContext, carrier_id: uuid.UUID, data: dict[str, Any]) -> Carrier:
    require_internal(ctx, INTERNAL_ONLY)
    carrier = _lock_carrier(carrier_id)
    changes: dict[str, Any] = {}
    for field in CARRIER_FIELDS:
        if field not in data:
            continue
        value = data[field]
        if value is None and field in ("name", "country_code", "integration_type"):
            message = "No puede ser nulo."
            raise ValidationError(message, details=field_error(field, message))
        if getattr(carrier, field) != value:
            changes[field] = value
            setattr(carrier, field, value)
    if changes:
        carrier.updated_by_id = ctx.user_id
        db.session.commit()
        _record(
            EVENT_CARRIER_UPDATED,
            ctx,
            {"carrier_id": carrier_id, "code": carrier.code, "changes": changes},
        )
    else:
        db.session.rollback()
    return get_carrier(ctx, carrier_id)


def set_carrier_active(ctx: AuthContext, carrier_id: uuid.UUID, active: bool) -> Carrier:
    require_internal(ctx, INTERNAL_ONLY)
    carrier = _lock_carrier(carrier_id)
    if carrier.is_active != active:
        if not active:
            on_the_road = db.session.scalar(
                sa.select(sa.func.count())
                .select_from(Shipment)
                .where(Shipment.carrier_id == carrier.id, Shipment.status.in_(ON_THE_ROAD))
            )
            if on_the_road:
                raise ConflictError(
                    "El transportista tiene envíos despachados o en camino.",
                    code="carrier_has_active_shipments",
                    details={"shipments": int(on_the_road)},
                )
        carrier.is_active = active
        carrier.updated_by_id = ctx.user_id
        db.session.commit()
        _record(
            EVENT_CARRIER_ENABLED if active else EVENT_CARRIER_DISABLED,
            ctx,
            {"carrier_id": carrier_id, "code": carrier.code},
        )
    else:
        db.session.rollback()
    return get_carrier(ctx, carrier_id)


# =========================================================================== services
def _service_row(carrier: Carrier, service_id: uuid.UUID) -> CarrierService:
    service = db.session.get(CarrierService, service_id)
    if service is None or service.carrier_id != carrier.id:
        raise NotFoundError(SERVICE_NOT_FOUND)
    return service


def _service_code_taken(carrier_id: uuid.UUID, code: str, exclude: uuid.UUID | None) -> bool:
    stmt = sa.select(CarrierService.id).where(
        CarrierService.carrier_id == carrier_id, CarrierService.code == code
    )
    if exclude is not None:
        stmt = stmt.where(CarrierService.id != exclude)
    return db.session.scalar(stmt) is not None


def _service_code_conflict() -> ConflictError:
    message = "El transportista ya tiene un servicio con ese código."
    return ConflictError(
        message, code="carrier_service_code_already_exists", details=field_error("code", message)
    )


def create_service(ctx: AuthContext, carrier_id: uuid.UUID, data: dict[str, Any]) -> CarrierService:
    require_internal(ctx, INTERNAL_ONLY)
    carrier = _lock_carrier(carrier_id)
    code = data["code"].upper()
    if _service_code_taken(carrier.id, code, None):
        raise _service_code_conflict()
    service = CarrierService(
        id=uuid.uuid4(),
        carrier_id=carrier.id,
        code=code,
        name=data["name"],
        service_type=data.get("service_type", "STANDARD"),
        max_weight_kg=data.get("max_weight_kg"),
        max_packages=data.get("max_packages"),
        is_active=data.get("is_active", True),
    )
    db.session.add(service)
    carrier.updated_by_id = ctx.user_id
    db.session.commit()
    _record(
        EVENT_SERVICE_CREATED,
        ctx,
        {"carrier_id": carrier_id, "service_id": service.id, "code": code},
    )
    return db.session.get(CarrierService, service.id)  # type: ignore[return-value]


def update_service(
    ctx: AuthContext, carrier_id: uuid.UUID, service_id: uuid.UUID, data: dict[str, Any]
) -> CarrierService:
    require_internal(ctx, INTERNAL_ONLY)
    carrier = _lock_carrier(carrier_id)
    service = _service_row(carrier, service_id)
    changes: dict[str, Any] = {}
    for field in SERVICE_FIELDS:
        if field not in data:
            continue
        value = data[field]
        if field == "code":
            value = value.upper()
            if value != service.code and _service_code_taken(carrier.id, value, service.id):
                raise _service_code_conflict()
        if value is None and field in ("name", "service_type", "is_active", "code"):
            message = "No puede ser nulo."
            raise ValidationError(message, details=field_error(field, message))
        if getattr(service, field) != value:
            changes[field] = value
            setattr(service, field, value)
    if changes:
        carrier.updated_by_id = ctx.user_id
        db.session.commit()
        _record(
            EVENT_SERVICE_UPDATED,
            ctx,
            {"carrier_id": carrier_id, "service_id": service_id, "changes": changes},
        )
    else:
        db.session.rollback()
    return db.session.get(CarrierService, service_id)  # type: ignore[return-value]


# =========================================================================== contacts
def _contact_row(carrier: Carrier, contact_id: uuid.UUID) -> CarrierContact:
    contact = db.session.get(CarrierContact, contact_id)
    if contact is None or contact.carrier_id != carrier.id or not contact.is_active:
        raise NotFoundError(CONTACT_NOT_FOUND)
    return contact


def _make_primary(carrier: Carrier, contact: CarrierContact) -> None:
    """At most one primary contact: demote the current one first (partial unique index)."""
    for other in carrier.contacts:
        if other.id != contact.id and other.is_primary:
            other.is_primary = False
    db.session.flush()
    contact.is_primary = True


def create_contact(ctx: AuthContext, carrier_id: uuid.UUID, data: dict[str, Any]) -> CarrierContact:
    require_internal(ctx, INTERNAL_ONLY)
    carrier = _lock_carrier(carrier_id)
    contact = CarrierContact(
        id=uuid.uuid4(),
        carrier_id=carrier.id,
        name=data["name"],
        role=data.get("role"),
        email=data.get("email"),
        phone=data.get("phone"),
        is_primary=False,
        is_active=True,
    )
    db.session.add(contact)
    db.session.flush()
    if data.get("is_primary"):
        _make_primary(carrier, contact)
    carrier.updated_by_id = ctx.user_id
    db.session.commit()
    _record(
        EVENT_CONTACT_CREATED,
        ctx,
        {"carrier_id": carrier_id, "contact_id": contact.id, "is_primary": contact.is_primary},
    )
    return db.session.get(CarrierContact, contact.id)  # type: ignore[return-value]


def update_contact(
    ctx: AuthContext, carrier_id: uuid.UUID, contact_id: uuid.UUID, data: dict[str, Any]
) -> CarrierContact:
    require_internal(ctx, INTERNAL_ONLY)
    carrier = _lock_carrier(carrier_id)
    contact = _contact_row(carrier, contact_id)
    changes: dict[str, Any] = {}
    for field in CONTACT_FIELDS:
        if field not in data:
            continue
        value = data[field]
        if field == "name" and value is None:
            message = "No puede ser nulo."
            raise ValidationError(message, details=field_error(field, message))
        if field == "is_primary":
            if value and not contact.is_primary:
                _make_primary(carrier, contact)
                changes[field] = True
            elif not value and contact.is_primary:
                contact.is_primary = False
                changes[field] = False
        elif getattr(contact, field) != value:
            changes[field] = value
            setattr(contact, field, value)
    if changes:
        carrier.updated_by_id = ctx.user_id
        db.session.commit()
        _record(
            EVENT_CONTACT_UPDATED,
            ctx,
            {"carrier_id": carrier_id, "contact_id": contact_id, "changes": changes},
        )
    else:
        db.session.rollback()
    return db.session.get(CarrierContact, contact_id)  # type: ignore[return-value]


def remove_contact(ctx: AuthContext, carrier_id: uuid.UUID, contact_id: uuid.UUID) -> Carrier:
    require_internal(ctx, INTERNAL_ONLY)
    carrier = _lock_carrier(carrier_id)
    contact = _contact_row(carrier, contact_id)
    contact.is_primary = False
    contact.is_active = False
    carrier.updated_by_id = ctx.user_id
    db.session.commit()
    _record(EVENT_CONTACT_REMOVED, ctx, {"carrier_id": carrier_id, "contact_id": contact_id})
    return get_carrier(ctx, carrier_id)


# =========================================================================== coverage
def replace_coverage(ctx: AuthContext, carrier_id: uuid.UUID, data: dict[str, Any]) -> Carrier:
    require_internal(ctx, INTERNAL_ONLY)
    carrier = _lock_carrier(carrier_id)
    service_ids = {service.id for service in carrier.services}
    rows = data["coverage"]
    for index, row in enumerate(rows):
        if row["service_id"] is not None and row["service_id"] not in service_ids:
            message = "El servicio no pertenece al transportista."
            raise ValidationError(
                message, details=field_error(f"coverage.{index}.service_id", message)
            )
    for old in list(carrier.coverage):
        db.session.delete(old)
    db.session.flush()
    for row in rows:
        db.session.add(
            CarrierCoverage(
                id=uuid.uuid4(),
                carrier_id=carrier.id,
                country_code=row["country_code"],
                province=row["province"],
                postal_code_from=row["postal_code_from"],
                postal_code_to=row["postal_code_to"],
                service_id=row["service_id"],
            )
        )
    carrier.updated_by_id = ctx.user_id
    db.session.flush()
    db.session.expire(carrier, ["coverage"])
    db.session.commit()
    _record(
        EVENT_COVERAGE_REPLACED,
        ctx,
        {
            "carrier_id": carrier_id,
            "rows": [
                {
                    "country_code": row["country_code"],
                    "province": row["province"],
                    "postal_code_from": row["postal_code_from"],
                    "postal_code_to": row["postal_code_to"],
                    "service_id": row["service_id"],
                }
                for row in rows
            ],
        },
    )
    return get_carrier(ctx, carrier_id)
