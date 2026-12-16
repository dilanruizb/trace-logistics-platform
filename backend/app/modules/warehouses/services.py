"""Warehouse and location rules (Etapa 4).

- Warehouses and locations are operator master data: only internal users read them
  (``warehouses.read``) or manage them (``warehouses.manage``). Customer users never see them.
- No physical deletion: ``is_active``. A warehouse or location with stock cannot be deactivated.
- Locations form a tree inside one warehouse. Type hierarchy, ``full_code`` and immutable structure
  are validated here and enforced again by PostgreSQL triggers.
- ``validate_ingress``: the single validation used by receipts and inventory for every location
  that receives goods (active warehouse, active, not inbound-blocked, storable, dedicated
  customer, capacity) under row locks. An inactive warehouse or location never holds stock.
- Blocking is per direction: ``inbound_blocked`` rejects every ingress (409
  ``location_inbound_blocked``); ``outbound_blocked`` rejects outbound operations (generic issues,
  reservation consumption, transfer dispatch: 409 ``location_outbound_blocked``) and contributes no
  stock to reservations. Outbound checks share-lock the locations (``lock_outbound_locations``):
  ``FOR SHARE`` conflicts with the ``FOR NO KEY UPDATE`` taken by ``PATCH /locations/{id}``, so a
  concurrent blocking change is serialized with the operation.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from decimal import Decimal
from typing import Any

import sqlalchemy as sa

from app.core.errors import (
    AppError,
    ConflictError,
    NotFoundError,
    ValidationError,
    field_error,
    register_constraint_error,
)
from app.core.events import EventStore
from app.core.permissions import AuthContext
from app.core.schemas import like_pattern, paginate
from app.core.tenancy import require_internal, scope_violation
from app.extensions import db
from app.modules.customers.models import Customer
from app.modules.inventory.models import InventoryBalance
from app.modules.products.models import Product
from app.modules.warehouses.models import STORABLE_LOCATION_TYPES, Location, Warehouse

READ = "warehouses.read"
MANAGE = "warehouses.manage"

WAREHOUSE_NOT_FOUND = "El depósito no existe."
LOCATION_NOT_FOUND = "La ubicación no existe."
WAREHOUSE_CODE_TAKEN = "Ya existe un depósito con ese código."
LOCATION_CODE_TAKEN = "Ya existe una ubicación con ese código en el mismo nivel."
HIERARCHY = (
    "Jerarquía inválida: un hijo debe ser de un nivel menor que su padre "
    "(ZONA > PASILLO > ESTANTERÍA/RACK > NIVEL > POSICIÓN); las especiales cuelgan del depósito "
    "o de una zona; posiciones y especiales no tienen hijas."
)

EVENT_WAREHOUSE_CREATED = "warehouse.created"
EVENT_WAREHOUSE_UPDATED = "warehouse.updated"
EVENT_WAREHOUSE_DISABLED = "warehouse.disabled"
EVENT_WAREHOUSE_ENABLED = "warehouse.enabled"
EVENT_LOCATION_CREATED = "location.created"
EVENT_LOCATION_UPDATED = "location.updated"
EVENT_LOCATION_DISABLED = "location.disabled"
EVENT_LOCATION_ENABLED = "location.enabled"
EVENT_LOCATION_BLOCK_CHANGED = "location.block_changed"
BLOCK_FIELDS = ("inbound_blocked", "outbound_blocked")

LOCATION_RANK = {"ZONE": 1, "AISLE": 2, "SHELF": 3, "RACK": 3, "LEVEL": 4, "POSITION": 5}
PHYSICAL_STATUSES = ("AVAILABLE", "BLOCKED", "INSPECTION")


register_constraint_error(
    "uq_warehouses_code", 409, "warehouse_code_already_exists", WAREHOUSE_CODE_TAKEN, field="code"
)
register_constraint_error(
    "trg_warehouses_code_immutable",
    409,
    "conflict",
    "El código de un depósito no puede cambiar.",
    field="code",
)
for _name in (
    "uq_locations_warehouse_full_code",
    "uq_locations_sibling_code",
    "uq_locations_root_code",
):
    register_constraint_error(
        _name, 409, "location_code_already_exists", LOCATION_CODE_TAKEN, field="code"
    )
register_constraint_error(
    "trg_locations_hierarchy", 422, "invalid_location_hierarchy", HIERARCHY, field="parent_id"
)
register_constraint_error(
    "fk_locations_parent_same_warehouse",
    422,
    "location_parent_mismatch",
    "La ubicación padre no pertenece al depósito.",
    field="parent_id",
)
register_constraint_error(
    "trg_locations_full_code",
    422,
    "validation_error",
    "El código completo no coincide con la jerarquía.",
    field="code",
)
register_constraint_error(
    "trg_locations_structure_immutable",
    409,
    "conflict",
    "La estructura de una ubicación no puede cambiar.",
)
register_constraint_error(
    "trg_inventory_balances_location_not_storable",
    422,
    "location_not_storable",
    "La ubicación no admite existencias.",
    field="location_id",
)


# --------------------------------------------------------------------------- helpers
def _ensure_reader(ctx: AuthContext) -> None:
    require_internal(ctx, "Los depósitos y ubicaciones solo son visibles para usuarios internos.")


def _ensure_manager(ctx: AuthContext) -> None:
    require_internal(ctx, "Los depósitos y ubicaciones solo los administran usuarios internos.")


def _locations_count() -> Any:
    return (
        sa.select(sa.func.count())
        .select_from(Location)
        .where(Location.warehouse_id == Warehouse.id)
        .correlate(Warehouse)
        .scalar_subquery()
    )


def _decorate_warehouses(rows: Iterable[Any]) -> list[Warehouse]:
    result = []
    for warehouse, count in rows:
        warehouse.locations_count = int(count or 0)
        result.append(warehouse)
    return result


def _active_customer(customer_id: uuid.UUID, field: str = "customer_id") -> Customer:
    customer = db.session.get(Customer, customer_id)
    if customer is None:
        message = "El cliente no existe."
        raise ValidationError(message, details=field_error(field, message))
    if not customer.is_active:
        message = "El cliente está inactivo."
        raise ConflictError(message, code="customer_inactive", details=field_error(field, message))
    return customer


def _stock_exists(*conditions: Any) -> bool:
    return bool(
        db.session.scalar(sa.select(sa.exists().where(InventoryBalance.quantity > 0, *conditions)))
    )


# --------------------------------------------------------------------------- warehouses
def list_warehouses(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    _ensure_reader(ctx)
    stmt = sa.select(Warehouse)
    if args.get("is_active") is not None:
        stmt = stmt.where(Warehouse.is_active.is_(args["is_active"]))
    if args.get("q"):
        pattern = like_pattern(args["q"])
        stmt = stmt.where(
            sa.or_(
                Warehouse.code.ilike(pattern, escape="\\"),
                Warehouse.name.ilike(pattern, escape="\\"),
                Warehouse.city.ilike(pattern, escape="\\"),
            )
        )
    page = paginate(stmt.order_by(Warehouse.code, Warehouse.id), args["page"], args["page_size"])
    counts = _warehouse_location_counts([w.id for w in page["items"]])
    for warehouse in page["items"]:
        warehouse.locations_count = counts.get(warehouse.id, 0)
    return page


def _warehouse_location_counts(ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not ids:
        return {}
    rows = db.session.execute(
        sa.select(Location.warehouse_id, sa.func.count())
        .where(Location.warehouse_id.in_(ids))
        .group_by(Location.warehouse_id)
    ).all()
    return {warehouse_id: int(count) for warehouse_id, count in rows}


def get_warehouse(ctx: AuthContext, warehouse_id: uuid.UUID) -> Warehouse:
    _ensure_reader(ctx)
    row = db.session.execute(
        sa.select(Warehouse, _locations_count()).where(Warehouse.id == warehouse_id)
    ).first()
    if row is None:
        raise NotFoundError(WAREHOUSE_NOT_FOUND)
    return _decorate_warehouses([row])[0]


def _lock_warehouse(warehouse_id: uuid.UUID) -> Warehouse:
    warehouse = db.session.scalar(
        sa.select(Warehouse)
        .where(Warehouse.id == warehouse_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    if warehouse is None:
        raise NotFoundError(WAREHOUSE_NOT_FOUND)
    return warehouse


def _validate_default_receiving(warehouse_id: uuid.UUID | None, location_id: uuid.UUID) -> None:
    field = "settings.default_receiving_location_id"
    location = db.session.get(Location, location_id)
    if location is None or location.warehouse_id != warehouse_id:
        message = "La ubicación no existe en este depósito."
        raise ValidationError(message, details=field_error(field, message))
    if not location.is_storable:
        message = "La ubicación de recepción debe admitir existencias (posición o especial)."
        raise ValidationError(
            message, code="location_not_storable", details=field_error(field, message)
        )
    if not location.is_active:
        message = "La ubicación está inactiva."
        raise ConflictError(message, code="location_inactive", details=field_error(field, message))


def _merge_settings(
    current: dict[str, Any], provided: dict[str, Any], warehouse_id: uuid.UUID | None
) -> dict[str, Any]:
    settings = {
        "default_receiving_location_id": current.get("default_receiving_location_id"),
        "notes": current.get("notes"),
    }
    if "default_receiving_location_id" in provided:
        location_id = provided["default_receiving_location_id"]
        if location_id is not None:
            _validate_default_receiving(warehouse_id, location_id)
        settings["default_receiving_location_id"] = str(location_id) if location_id else None
    if "notes" in provided:
        settings["notes"] = provided["notes"]
    return settings


def create_warehouse(ctx: AuthContext, data: dict[str, Any]) -> Warehouse:
    _ensure_manager(ctx)
    if db.session.scalar(sa.select(Warehouse.id).where(Warehouse.code == data["code"])):
        raise ConflictError(
            WAREHOUSE_CODE_TAKEN,
            code="warehouse_code_already_exists",
            details=field_error("code", WAREHOUSE_CODE_TAKEN),
        )
    settings = _merge_settings({}, data.get("settings") or {}, None)
    warehouse = Warehouse(
        id=uuid.uuid4(),
        code=data["code"],
        name=data["name"],
        address=data.get("address"),
        city=data.get("city"),
        province=data.get("province"),
        country_code=data.get("country_code") or "AR",
        is_active=True,
        settings=settings,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    db.session.add(warehouse)
    db.session.commit()
    EventStore.record(
        EVENT_WAREHOUSE_CREATED,
        actor_user_id=ctx.user_id,
        payload={"warehouse_id": warehouse.id, "code": warehouse.code, "name": warehouse.name},
    )
    return get_warehouse(ctx, warehouse.id)


def update_warehouse(ctx: AuthContext, warehouse_id: uuid.UUID, data: dict[str, Any]) -> Warehouse:
    _ensure_manager(ctx)
    warehouse = _lock_warehouse(warehouse_id)
    changes: dict[str, Any] = {
        field: data[field]
        for field in ("name", "address", "city", "province", "country_code")
        if field in data and getattr(warehouse, field) != data[field]
    }
    if "settings" in data:
        settings = _merge_settings(warehouse.settings or {}, data["settings"], warehouse.id)
        if settings != (warehouse.settings or {}):
            changes["settings"] = settings
    if not changes:
        db.session.rollback()
        return get_warehouse(ctx, warehouse_id)
    for field, value in changes.items():
        setattr(warehouse, field, value)
    warehouse.updated_by_id = ctx.user_id
    db.session.commit()
    EventStore.record(
        EVENT_WAREHOUSE_UPDATED,
        actor_user_id=ctx.user_id,
        payload={"warehouse_id": warehouse_id, "code": warehouse.code, "changes": changes},
    )
    return get_warehouse(ctx, warehouse_id)


def set_warehouse_active(ctx: AuthContext, warehouse_id: uuid.UUID, active: bool) -> Warehouse:
    _ensure_manager(ctx)
    warehouse = _lock_warehouse(warehouse_id)
    if warehouse.is_active == active:
        db.session.rollback()
        return get_warehouse(ctx, warehouse_id)
    # Physical stock or goods in transit towards the warehouse block the deactivation.
    if not active and _stock_exists(InventoryBalance.warehouse_id == warehouse.id):
        raise ConflictError(
            "El depósito tiene existencia física o mercadería en tránsito hacia él.",
            code="warehouse_has_stock",
        )
    warehouse.is_active = active
    warehouse.updated_by_id = ctx.user_id
    db.session.commit()
    EventStore.record(
        EVENT_WAREHOUSE_ENABLED if active else EVENT_WAREHOUSE_DISABLED,
        actor_user_id=ctx.user_id,
        payload={"warehouse_id": warehouse_id, "code": warehouse.code},
    )
    return get_warehouse(ctx, warehouse_id)


# --------------------------------------------------------------------------- locations
def list_locations(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    _ensure_reader(ctx)
    stmt = sa.select(Location)
    for field in ("warehouse_id", "parent_id", "location_type", "special_purpose", "customer_id"):
        if args.get(field) is not None:
            stmt = stmt.where(getattr(Location, field) == args[field])
    if args.get("storable_only"):
        stmt = stmt.where(Location.is_storable.is_(True))
    if args.get("is_active") is not None:
        stmt = stmt.where(Location.is_active.is_(args["is_active"]))
    if args.get("q"):
        pattern = like_pattern(args["q"])
        stmt = stmt.where(
            sa.or_(
                Location.full_code.ilike(pattern, escape="\\"),
                Location.name.ilike(pattern, escape="\\"),
            )
        )
    page = paginate(stmt.order_by(Location.full_code, Location.id), args["page"], args["page_size"])
    counts = _children_counts([loc.id for loc in page["items"]])
    for location in page["items"]:
        location.children_count = counts.get(location.id, 0)
    return page


def _children_counts(ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not ids:
        return {}
    rows = db.session.execute(
        sa.select(Location.parent_id, sa.func.count())
        .where(Location.parent_id.in_(ids))
        .group_by(Location.parent_id)
    ).all()
    return {parent_id: int(count) for parent_id, count in rows}


def get_location(ctx: AuthContext, location_id: uuid.UUID) -> Location:
    _ensure_reader(ctx)
    return _location_with_meta(location_id)


def _location_with_meta(location_id: uuid.UUID) -> Location:
    location = db.session.get(Location, location_id)
    if location is None:
        raise NotFoundError(LOCATION_NOT_FOUND)
    location.children_count = _children_counts([location.id]).get(location.id, 0)
    return location


def location_tree(ctx: AuthContext, warehouse_id: uuid.UUID) -> list[dict[str, Any]]:
    _ensure_reader(ctx)
    if db.session.get(Warehouse, warehouse_id) is None:
        raise NotFoundError(WAREHOUSE_NOT_FOUND)
    locations = list(
        db.session.scalars(
            sa.select(Location)
            .where(Location.warehouse_id == warehouse_id)
            .order_by(Location.full_code, Location.id)
        )
    )
    children: dict[uuid.UUID | None, list[Location]] = {}
    for location in locations:
        children.setdefault(location.parent_id, []).append(location)
    for location in locations:
        location.children_count = len(children.get(location.id, []))
        location.children = children.get(location.id, [])
    return children.get(None, [])  # type: ignore[return-value]


def _lock_location(location_id: uuid.UUID) -> Location:
    location = db.session.scalar(
        sa.select(Location)
        .where(Location.id == location_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    if location is None:
        raise NotFoundError(LOCATION_NOT_FOUND)
    return location


def _check_hierarchy(location_type: str, parent: Location | None) -> None:
    if parent is None:
        return
    parent_type = parent.location_type
    ok = parent_type not in STORABLE_LOCATION_TYPES and (
        parent_type == "ZONE"
        if location_type == "SPECIAL"
        else LOCATION_RANK[location_type] > LOCATION_RANK[parent_type]
    )
    if not ok:
        raise ValidationError(
            HIERARCHY,
            code="invalid_location_hierarchy",
            details=field_error("parent_id", HIERARCHY),
        )


def _code_taken(warehouse_id: uuid.UUID, parent_id: uuid.UUID | None, code: str) -> bool:
    stmt = sa.select(Location.id).where(
        Location.warehouse_id == warehouse_id, Location.code == code
    )
    stmt = stmt.where(
        Location.parent_id.is_(None) if parent_id is None else Location.parent_id == parent_id
    )
    return db.session.scalar(stmt) is not None


def _check_dedication(ctx: AuthContext, customer_id: uuid.UUID | None) -> None:
    if customer_id is None:
        return
    if not ctx.can_access(MANAGE, customer_id):
        raise scope_violation()
    _active_customer(customer_id)


def create_location(ctx: AuthContext, data: dict[str, Any]) -> Location:
    _ensure_manager(ctx)
    warehouse = db.session.scalar(
        sa.select(Warehouse).where(Warehouse.id == data["warehouse_id"]).with_for_update(read=True)
    )
    if warehouse is None:
        raise ValidationError(
            WAREHOUSE_NOT_FOUND, details=field_error("warehouse_id", WAREHOUSE_NOT_FOUND)
        )
    if not warehouse.is_active:
        message = "El depósito está inactivo."
        raise ConflictError(
            message, code="warehouse_inactive", details=field_error("warehouse_id", message)
        )
    location_type = data["location_type"]
    special_purpose = data.get("special_purpose")
    if location_type == "SPECIAL" and not special_purpose:
        message = "Indique el propósito de la ubicación especial."
        raise ValidationError(message, details=field_error("special_purpose", message))
    if location_type != "SPECIAL" and special_purpose:
        message = "El propósito solo aplica a ubicaciones especiales."
        raise ValidationError(message, details=field_error("special_purpose", message))

    parent = None
    if data.get("parent_id") is not None:
        parent = db.session.scalar(
            sa.select(Location).where(Location.id == data["parent_id"]).with_for_update(read=True)
        )
        if parent is None or parent.warehouse_id != warehouse.id:
            message = "La ubicación padre no existe en el depósito."
            raise ValidationError(
                message,
                code="location_parent_mismatch",
                details=field_error("parent_id", message),
            )
        if not parent.is_active:
            message = "La ubicación padre está inactiva."
            raise ConflictError(
                message, code="location_inactive", details=field_error("parent_id", message)
            )
    _check_hierarchy(location_type, parent)

    code = data["code"]
    if _code_taken(warehouse.id, parent.id if parent else None, code):
        raise ConflictError(
            LOCATION_CODE_TAKEN,
            code="location_code_already_exists",
            details=field_error("code", LOCATION_CODE_TAKEN),
        )
    full_code = f"{parent.full_code if parent else warehouse.code}/{code}"
    if len(full_code) > 200:
        message = "La jerarquía es demasiado profunda: el código completo supera 200 caracteres."
        raise ValidationError(message, details=field_error("code", message))
    _check_dedication(ctx, data.get("customer_id"))

    location = Location(
        id=uuid.uuid4(),
        warehouse_id=warehouse.id,
        parent_id=parent.id if parent else None,
        location_type=location_type,
        special_purpose=special_purpose,
        code=code,
        full_code=full_code,
        name=data.get("name"),
        is_storable=location_type in STORABLE_LOCATION_TYPES,
        customer_id=data.get("customer_id"),
        max_units=data.get("max_units"),
        max_weight_kg=data.get("max_weight_kg"),
        max_volume_m3=data.get("max_volume_m3"),
        inbound_blocked=False,
        outbound_blocked=False,
        is_active=True,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    db.session.add(location)
    db.session.commit()
    EventStore.record(
        EVENT_LOCATION_CREATED,
        actor_user_id=ctx.user_id,
        customer_id=location.customer_id,
        payload={
            "location_id": location.id,
            "warehouse_id": warehouse.id,
            "full_code": full_code,
            "location_type": location_type,
        },
    )
    return _location_with_meta(location.id)


def _subtree_condition(location: Location) -> Any:
    """Balances at ``location`` or any of its descendants (same warehouse, full_code prefix)."""
    prefix = like_pattern(location.full_code + "/")[1:]  # escaped "<full_code>/%"
    subtree = sa.select(Location.id).where(
        Location.warehouse_id == location.warehouse_id,
        sa.or_(Location.id == location.id, Location.full_code.like(prefix, escape="\\")),
    )
    return InventoryBalance.location_id.in_(subtree)


def update_location(ctx: AuthContext, location_id: uuid.UUID, data: dict[str, Any]) -> Location:
    _ensure_manager(ctx)
    location = _lock_location(location_id)
    fields = ("name", "customer_id", "max_units", "max_weight_kg", "max_volume_m3", *BLOCK_FIELDS)
    changes = {f: data[f] for f in fields if f in data and getattr(location, f) != data[f]}
    if not changes:
        db.session.rollback()
        return _location_with_meta(location_id)
    if "customer_id" in changes:
        if location.customer_id is not None and not ctx.can_access(MANAGE, location.customer_id):
            raise scope_violation()
        new_customer = changes["customer_id"]
        _check_dedication(ctx, new_customer)
        if new_customer is not None and _stock_exists(
            _subtree_condition(location), InventoryBalance.customer_id != new_customer
        ):
            message = "La ubicación tiene existencias de otro cliente."
            raise ConflictError(
                message,
                code="location_customer_mismatch",
                details=field_error("customer_id", message),
            )
    block_before = {f: getattr(location, f) for f in BLOCK_FIELDS}
    for field, value in changes.items():
        setattr(location, field, value)
    block_after = {f: getattr(location, f) for f in BLOCK_FIELDS}
    location.updated_by_id = ctx.user_id
    db.session.commit()
    if block_before != block_after:
        EventStore.record(
            EVENT_LOCATION_BLOCK_CHANGED,
            actor_user_id=ctx.user_id,
            customer_id=location.customer_id,
            payload={
                "location_id": location_id,
                "warehouse_id": location.warehouse_id,
                "full_code": location.full_code,
                "before": block_before,
                "after": block_after,
            },
        )
    EventStore.record(
        EVENT_LOCATION_UPDATED,
        actor_user_id=ctx.user_id,
        customer_id=location.customer_id,
        payload={
            "location_id": location_id,
            "full_code": location.full_code,
            "changes": {k: (str(v) if v is not None else None) for k, v in changes.items()},
        },
    )
    return _location_with_meta(location_id)


def set_location_active(ctx: AuthContext, location_id: uuid.UUID, active: bool) -> Location:
    _ensure_manager(ctx)
    location = _lock_location(location_id)
    if location.is_active == active:
        db.session.rollback()
        return _location_with_meta(location_id)
    if active:
        if not location.warehouse.is_active:
            raise ConflictError("El depósito está inactivo.", code="warehouse_inactive")
        if location.parent_id is not None:
            parent = db.session.get(Location, location.parent_id)
            if parent is not None and not parent.is_active:
                raise ConflictError(
                    "La ubicación padre está inactiva: actívela primero.",
                    code="location_inactive",
                )
    else:
        if _stock_exists(InventoryBalance.location_id == location.id):
            raise ConflictError(
                "La ubicación tiene existencias (o mercadería en tránsito hacia ella).",
                code="location_has_stock",
            )
        has_active_children = db.session.scalar(
            sa.select(
                sa.exists().where(Location.parent_id == location.id, Location.is_active.is_(True))
            )
        )
        if has_active_children:
            raise ConflictError(
                "La ubicación tiene ubicaciones hijas activas.",
                code="location_has_active_children",
            )
    location.is_active = active
    location.updated_by_id = ctx.user_id
    db.session.commit()
    EventStore.record(
        EVENT_LOCATION_ENABLED if active else EVENT_LOCATION_DISABLED,
        actor_user_id=ctx.user_id,
        customer_id=location.customer_id,
        payload={"location_id": location_id, "full_code": location.full_code},
    )
    return _location_with_meta(location_id)


# --------------------------------------------------------------------------- operational helpers
def lock_warehouse_for_operation(warehouse_id: uuid.UUID, field: str = "warehouse_id") -> Warehouse:
    """Share-lock an active warehouse referenced in a request (422 unknown / 409 inactive).

    Serializes with the deactivation (which takes a stronger lock and checks the stock)."""
    warehouse = db.session.scalar(
        sa.select(Warehouse)
        .where(Warehouse.id == warehouse_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    if warehouse is None:
        raise ValidationError(WAREHOUSE_NOT_FOUND, details=field_error(field, WAREHOUSE_NOT_FOUND))
    if not warehouse.is_active:
        message = "El depósito está inactivo."
        raise ConflictError(message, code="warehouse_inactive", details=field_error(field, message))
    return warehouse


def get_location_reference(location_id: uuid.UUID, field: str = "location_id") -> Location:
    """Location referenced in a request body (422 if it does not exist)."""
    location = db.session.get(Location, location_id)
    if location is None:
        raise ValidationError(LOCATION_NOT_FOUND, details=field_error(field, LOCATION_NOT_FOUND))
    return location


def lock_locations(location_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, Location]:
    """Lock destination locations (FOR NO KEY UPDATE, ordered by id) so that capacity, blocking and
    deactivation checks are serialized with every other writer of those locations."""
    ids = sorted(set(location_ids), key=str)
    if not ids:
        return {}
    rows = db.session.scalars(
        sa.select(Location)
        .where(Location.id.in_(ids))
        .order_by(Location.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).all()
    return {location.id: location for location in rows}


def lock_outbound_locations(
    location_ids: Iterable[uuid.UUID],
) -> dict[uuid.UUID, Location]:
    """Share-lock (``FOR SHARE``, ordered by id) the locations goods leave from, so that the
    ``outbound_blocked`` flag read here cannot change until the transaction ends (the blocking
    change takes ``FOR NO KEY UPDATE``, which conflicts with ``FOR SHARE``). Take these locks before
    locking balances (same order as every ingress: locations, then balances)."""
    ids = sorted(set(location_ids), key=str)
    if not ids:
        return {}
    rows = db.session.scalars(
        sa.select(Location)
        .where(Location.id.in_(ids))
        .order_by(Location.id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    ).all()
    return {location.id: location for location in rows}


def outbound_blocked_error(location: Location, field: str | None = None) -> ConflictError:
    message = "La ubicación está bloqueada para salidas."
    details: dict[str, Any] = {"location_id": str(location.id), "location_code": location.full_code}
    if field:
        details.update(field_error(field, message))
    return ConflictError(message, code="location_outbound_blocked", details=details)


def check_outbound(
    locations: Iterable[tuple[uuid.UUID, str | None]],
) -> dict[uuid.UUID, Location]:
    """Share-lock the origin locations of an outbound operation and reject the ones blocked for
    outbound (409 ``location_outbound_blocked``). ``locations``: ``(location_id, field)`` pairs; the
    first field reported for a location is used in the error."""
    fields: dict[uuid.UUID, str | None] = {}
    for location_id, field in locations:
        fields.setdefault(location_id, field)
    locked = lock_outbound_locations(fields)
    for location_id in sorted(fields, key=str):
        location = locked.get(location_id)
        if location is not None and location.outbound_blocked:
            raise outbound_blocked_error(location, fields[location_id])
    return locked


def lock_locations_mixed(shared: Iterable[uuid.UUID], exclusive: Iterable[uuid.UUID]) -> None:
    """Lock several locations in one stable order (by id): ``exclusive`` ones ``FOR NO KEY UPDATE``
    (ingress) and the remaining ``shared`` ones ``FOR SHARE`` (outbound). Used by operations that
    have both an origin and a destination in different warehouses, so that two opposite operations
    never wait on each other in reverse order."""
    exclusive_ids = set(exclusive)
    for location_id in sorted(set(shared) | exclusive_ids, key=str):
        stmt = sa.select(Location.id).where(Location.id == location_id)
        if location_id in exclusive_ids:
            stmt = stmt.with_for_update(key_share=True)
        else:
            stmt = stmt.with_for_update(read=True)
        db.session.execute(stmt)


def effective_customer_id(location: Location) -> uuid.UUID | None:
    """Customer the location (or its nearest dedicated ancestor) is dedicated to."""
    current: Location | None = location
    depth = 0
    while current is not None and depth < 16:
        if current.customer_id is not None:
            return current.customer_id
        current = db.session.get(Location, current.parent_id) if current.parent_id else None
        depth += 1
    return None


def _location_error(
    error: type[AppError], code: str, message: str, field: str, **details: Any
) -> AppError:
    return error(message, code=code, details={**field_error(field, message), **details})


def validate_location_state(
    location: Location,
    *,
    warehouse_id: uuid.UUID | None,
    customer_id: uuid.UUID,
    field: str = "location_id",
    check_blocked: bool = True,
) -> None:
    """Rules for a location that receives goods (except capacity, see ``check_capacity``)."""
    if warehouse_id is not None and location.warehouse_id != warehouse_id:
        raise _location_error(
            ValidationError,
            "location_warehouse_mismatch",
            "La ubicación no pertenece al depósito de la operación.",
            field,
        )
    if not location.is_active:
        raise _location_error(
            ConflictError, "location_inactive", "La ubicación está inactiva.", field
        )
    if not location.is_storable:
        raise _location_error(
            ValidationError,
            "location_not_storable",
            "La ubicación no admite existencias: use una posición o una ubicación especial.",
            field,
        )
    if check_blocked and location.inbound_blocked:
        raise _location_error(
            ConflictError,
            "location_inbound_blocked",
            "La ubicación está bloqueada para ingresos.",
            field,
        )
    dedicated = effective_customer_id(location)
    if dedicated is not None and dedicated != customer_id:
        raise _location_error(
            ConflictError,
            "location_customer_mismatch",
            "La ubicación está dedicada a otro cliente.",
            field,
        )


def check_capacity(
    location: Location,
    incoming: Iterable[tuple[Product, Decimal]],
    *,
    field: str = "location_id",
) -> None:
    """Units, weight and volume limits of ``location`` with the physical stock already there plus
    ``incoming``. Weight / volume only count products that declare them. Call with the location
    locked (``lock_locations``)."""
    limits = (location.max_units, location.max_weight_kg, location.max_volume_m3)
    if all(limit is None for limit in limits):
        return
    incoming = list(incoming)
    current_units, current_weight, current_volume = db.session.execute(
        sa.select(
            sa.func.coalesce(sa.func.sum(InventoryBalance.quantity), 0),
            sa.func.coalesce(sa.func.sum(InventoryBalance.quantity * Product.weight_kg), 0),
            sa.func.coalesce(sa.func.sum(InventoryBalance.quantity * Product.volume_m3), 0),
        )
        .join(Product, Product.id == InventoryBalance.product_id)
        .where(
            InventoryBalance.location_id == location.id,
            InventoryBalance.stock_status.in_(PHYSICAL_STATUSES),
        )
    ).one()
    measures = (
        ("units", location.max_units, Decimal(current_units), lambda p: Decimal(1)),
        ("weight_kg", location.max_weight_kg, Decimal(current_weight), lambda p: p.weight_kg),
        ("volume_m3", location.max_volume_m3, Decimal(current_volume), lambda p: p.volume_m3),
    )
    for measure, limit, current, factor in measures:
        if limit is None:
            continue
        adding = sum(
            (qty * factor(product) for product, qty in incoming if factor(product) is not None),
            Decimal(0),
        )
        if adding > 0 and current + adding > limit:
            raise _location_error(
                ConflictError,
                "location_capacity_exceeded",
                "La ubicación no tiene capacidad suficiente.",
                field,
                measure=measure,
                limit=str(limit),
                current=str(current),
                incoming=str(adding),
            )


@dataclass
class Ingress:
    """A location that receives goods: ``incoming`` is what physically enters it (empty when the
    goods only change status inside the location or are in transit towards it). ``field`` names
    the request field for state errors; ``capacity_field`` the one for capacity errors."""

    location: Location
    incoming: list[tuple[Product, Decimal]] = dataclass_field(default_factory=list)
    field: str = "location_id"
    capacity_field: str | None = None


def validate_ingress(
    entries: Iterable[Ingress],
    *,
    customer_id: uuid.UUID,
    warehouse_id: uuid.UUID | None = None,
    warehouse_field: str | None = None,
) -> dict[uuid.UUID, Location]:
    """Single validation for every ingress of stock (receipt, relocation, positive adjustment,
    transfer dispatch/reception/cancellation, reversal, discrepancy release).

    Locks (share) the warehouses of the destination locations and then the locations (stable
    order) and checks: warehouse active, location in the operation warehouse (when given),
    active, storable, not inbound-blocked, dedicated to the same customer, and capacity for what
    enters.
    Returns the locked locations by id. Raises before any balance is touched."""
    entries = list(entries)
    if not entries:
        return {}
    warehouse_fields: dict[uuid.UUID, str] = {}
    if warehouse_id is not None:
        # Locations of another warehouse fail below with ``location_warehouse_mismatch``.
        warehouse_fields[warehouse_id] = warehouse_field or entries[0].field
    else:
        for entry in entries:
            warehouse_fields.setdefault(entry.location.warehouse_id, warehouse_field or entry.field)
    for wh_id in sorted(warehouse_fields, key=str):
        lock_warehouse_for_operation(wh_id, warehouse_fields[wh_id])

    locked = lock_locations(entry.location.id for entry in entries)
    for entry in entries:
        validate_location_state(
            locked[entry.location.id],
            warehouse_id=warehouse_id,
            customer_id=customer_id,
            field=entry.field,
        )
    incoming: dict[uuid.UUID, list[tuple[Product, Decimal]]] = {}
    capacity_fields: dict[uuid.UUID, str] = {}
    for entry in entries:
        if not entry.incoming:
            continue
        incoming.setdefault(entry.location.id, []).extend(entry.incoming)
        capacity_fields.setdefault(entry.location.id, entry.capacity_field or entry.field)
    for location_id, goods in incoming.items():
        check_capacity(locked[location_id], goods, field=capacity_fields[location_id])
    return locked
