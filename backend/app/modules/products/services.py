"""Product and identifier rules.

- Every product belongs to one customer; SKU unique per customer (case-insensitive), immutable.
- Ownership only changes through ``transfer_owner`` (global scope, reason, audited); PostgreSQL
  rejects any other change of ``products.customer_id`` (``trg_products_owner_locked``).
- Inactive products accept no new identifiers, lots or serials (``ensure_product_operable``).
- TRACE never invents official commercial codes (EAN/UPC/GTIN): barcodes are entered and their
  check digit validated. Only INTERNAL and QR values are generated, as opaque random tokens.
"""

from __future__ import annotations

import re
import secrets
import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import sqlalchemy as sa

from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
    register_constraint_error,
)
from app.core.events import EventStore
from app.core.permissions import AuthContext
from app.core.schemas import like_pattern
from app.core.tenancy import apply_customer_filter, resolve_target_customer, scope_violation
from app.extensions import db
from app.modules.categories import services as categories
from app.modules.categories.models import Category
from app.modules.customers.models import Customer
from app.modules.lots.models import Lot, Serial
from app.modules.products.models import Product, ProductIdentifier

READ = "products.read"
PRODUCT_NOT_FOUND = "El producto no existe."
IDENTIFIER_NOT_FOUND = "El identificador no existe."

SKU_TAKEN = "Ya existe un producto con ese SKU para el cliente."
INTERNAL_CODE_TAKEN = "Ya existe un producto con ese código interno para el cliente."
IDENTIFIER_TAKEN = "El identificador ya está registrado para un producto del cliente."
TRACKING_LOCKED = "El tipo de seguimiento no puede cambiar: el producto ya tiene lotes o series."
PRODUCT_INACTIVE = "El producto está inactivo: no admite nuevas operaciones."
PRODUCT_HAS_OPERATIONS = (
    "El producto tiene recepciones, existencias, movimientos o reservas: no puede cambiar de dueño."
)

EVENT_CREATED = "product.created"
EVENT_UPDATED = "product.updated"
EVENT_DISABLED = "product.disabled"
EVENT_ENABLED = "product.enabled"
EVENT_TRANSFERRED = "product.owner_transferred"
EVENT_IDENTIFIER_CREATED = "product_identifier.created"
EVENT_IDENTIFIER_UPDATED = "product_identifier.updated"

UPDATABLE_FIELDS = (
    "name",
    "description",
    "brand",
    "model",
    "category_id",
    "internal_code",
    "unit_of_measure",
    "weight_kg",
    "length_cm",
    "width_cm",
    "height_cm",
    "volume_m3",
    "tracking_type",
    "requires_expiration",
)
DIMENSIONS = ("length_cm", "width_cm", "height_cm")
VOLUME_QUANTUM = Decimal("0.000001")


def _field_error(field: str, message: str) -> dict[str, Any]:
    return {"errors": {"json": {field: [message]}}}


register_constraint_error(
    "uq_products_customer_sku", 409, "sku_already_exists", SKU_TAKEN, field="sku"
)
register_constraint_error(
    "uq_products_customer_internal_code",
    409,
    "internal_code_already_exists",
    INTERNAL_CODE_TAKEN,
    field="internal_code",
)
register_constraint_error(
    "uq_product_identifiers_customer_value",
    409,
    "identifier_already_exists",
    IDENTIFIER_TAKEN,
    field="value",
)
register_constraint_error(
    "uq_product_identifiers_primary",
    409,
    "conflict",
    "El producto ya tiene un identificador principal.",
    field="is_primary",
)
register_constraint_error(
    "trg_products_tracking_locked",
    409,
    "tracking_type_locked",
    TRACKING_LOCKED,
    field="tracking_type",
)
register_constraint_error(
    "trg_products_sku_immutable",
    409,
    "conflict",
    "El SKU de un producto no puede cambiar.",
    field="sku",
)
register_constraint_error(
    "trg_products_owner_locked",
    409,
    "owner_change_not_allowed",
    "La propiedad de un producto solo cambia mediante una transferencia.",
)
register_constraint_error(
    "trg_products_category_scope",
    422,
    "category_scope_mismatch",
    "La categoría pertenece a otro cliente.",
    field="category_id",
)
register_constraint_error("trg_catalog_product_inactive", 409, "product_inactive", PRODUCT_INACTIVE)
register_constraint_error(
    "ck_products_volume_matches_dimensions",
    422,
    "validation_error",
    "El volumen no coincide con las dimensiones.",
    field="volume_m3",
)
register_constraint_error(
    "ck_products_volume_positive",
    422,
    "validation_error",
    "El volumen calculado es demasiado chico.",
    field="volume_m3",
)
register_constraint_error(
    "ck_products_expiration_requires_lot",
    422,
    "validation_error",
    "El vencimiento obligatorio solo aplica a productos con lote.",
    field="requires_expiration",
)


# --------------------------------------------------------------------------- helpers
def _count(model: Any) -> Any:
    return (
        sa.select(sa.func.count())
        .select_from(model)
        .where(model.product_id == Product.id)
        .correlate(Product)
        .scalar_subquery()
    )


def _select_with_meta() -> tuple[Any, Any]:
    paths = categories._paths_cte()
    stmt = sa.select(
        Product,
        paths.c.path,
        _count(ProductIdentifier).label("identifiers_count"),
        _count(Lot).label("lots_count"),
        _count(Serial).label("serials_count"),
    ).outerjoin(paths, paths.c.id == Product.category_id)
    return stmt, paths


def _decorate(rows: Any) -> list[Product]:
    result = []
    for product, path, identifiers_count, lots_count, serials_count in rows:
        product.category_path = path
        product.identifiers_count = identifiers_count
        product.lots_count = lots_count
        product.serials_count = serials_count
        result.append(product)
    return result


def _get_meta(product_id: uuid.UUID) -> Product | None:
    stmt, _ = _select_with_meta()
    rows = db.session.execute(stmt.where(Product.id == product_id)).unique().all()
    decorated = _decorate(rows)
    return decorated[0] if decorated else None


def find_visible_product(ctx: AuthContext, product_id: uuid.UUID) -> Product | None:
    product = db.session.get(Product, product_id)
    if product is None or not ctx.can_access(READ, product.customer_id):
        return None
    return product


def lock_product(ctx: AuthContext, permission: str, product_id: uuid.UUID) -> Product:
    """Row-lock a product the caller can modify with ``permission`` (404 / 403 otherwise)."""
    if find_visible_product(ctx, product_id) is None:
        raise NotFoundError(PRODUCT_NOT_FOUND)
    product = db.session.scalar(
        sa.select(Product)
        .where(Product.id == product_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if product is None:
        raise NotFoundError(PRODUCT_NOT_FOUND)
    if not ctx.can_access(permission, product.customer_id):
        raise scope_violation()
    return product


def ensure_product_operable(product: Product) -> None:
    """New operations (identifiers, lots, serials and, later, inventory) need an active product."""
    if not product.is_active:
        raise ConflictError(PRODUCT_INACTIVE, code="product_inactive")


def resolve_product_for_operation(
    ctx: AuthContext, permission: str, product_id: uuid.UUID
) -> Product:
    """Product referenced in a request body: unknown/out of scope -> 422; not writable -> 403;
    inactive -> 409. The product row is share-locked until the transaction ends."""
    product = find_visible_product(ctx, product_id)
    if product is None:
        raise ValidationError(
            PRODUCT_NOT_FOUND, details=_field_error("product_id", PRODUCT_NOT_FOUND)
        )
    if not ctx.can_access(permission, product.customer_id):
        raise scope_violation()
    product = db.session.scalar(
        sa.select(Product)
        .where(Product.id == product_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    ensure_product_operable(product)
    return product


def _active_customer(customer_id: uuid.UUID, field: str = "customer_id") -> Customer:
    customer = db.session.get(Customer, customer_id)
    if customer is None:
        raise ValidationError(
            "El cliente no existe.", details=_field_error(field, "El cliente no existe.")
        )
    if not customer.is_active:
        raise ConflictError(
            "El cliente está inactivo.",
            code="customer_inactive",
            details=_field_error(field, "El cliente está inactivo."),
        )
    return customer


def _sku_taken(customer_id: uuid.UUID, sku: str, exclude: uuid.UUID | None = None) -> bool:
    stmt = sa.select(Product.id).where(
        Product.customer_id == customer_id, sa.func.upper(Product.sku) == sku.upper()
    )
    if exclude is not None:
        stmt = stmt.where(Product.id != exclude)
    return db.session.scalar(stmt) is not None


def _internal_code_taken(
    customer_id: uuid.UUID, code: str | None, exclude: uuid.UUID | None = None
) -> bool:
    if not code:
        return False
    stmt = sa.select(Product.id).where(
        Product.customer_id == customer_id,
        sa.func.upper(Product.internal_code) == code.upper(),
    )
    if exclude is not None:
        stmt = stmt.where(Product.id != exclude)
    return db.session.scalar(stmt) is not None


def _apply_measures(values: dict[str, Any], provided: dict[str, Any]) -> None:
    """Compute ``volume_m3`` from the three dimensions when all are known."""
    dims = [values.get(d) for d in DIMENSIONS]
    if all(d is not None for d in dims):
        computed = (dims[0] * dims[1] * dims[2] / Decimal(1_000_000)).quantize(
            VOLUME_QUANTUM, rounding=ROUND_HALF_UP
        )
        given = provided.get("volume_m3")
        if given is not None and given != computed:
            message = f"Con largo, ancho y alto el volumen se calcula ({computed} m³)."
            raise ValidationError(message, details=_field_error("volume_m3", message))
        if computed <= 0:
            message = "El volumen calculado es demasiado chico."
            raise ValidationError(message, details=_field_error("volume_m3", message))
        values["volume_m3"] = computed


def _check_tracking(values: dict[str, Any]) -> None:
    if values.get("requires_expiration") and values.get("tracking_type") != "LOT":
        message = "El vencimiento obligatorio solo aplica a productos con seguimiento por lote."
        raise ValidationError(message, details=_field_error("requires_expiration", message))


def _has_tracking_records(product_id: uuid.UUID) -> bool:
    return bool(
        db.session.scalar(
            sa.select(
                sa.or_(
                    sa.exists().where(Lot.product_id == product_id),
                    sa.exists().where(Serial.product_id == product_id),
                )
            )
        )
    )


def _has_operations(product_id: uuid.UUID) -> bool:
    """Receipts, stock, movements, transfers or reservations reference the product with
    ``ON UPDATE RESTRICT``: its owner can no longer change."""
    from app.modules.inventory.services import product_has_operations

    return product_has_operations(product_id)


def _snapshot(product: Product) -> dict[str, Any]:
    return {"product_id": product.id, "sku": product.sku, "name": product.name}


def _jsonable(changes: dict[str, Any]) -> dict[str, Any]:
    return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in changes.items()}


# --------------------------------------------------------------------------- products
def list_products(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    stmt, _ = _select_with_meta()
    stmt = apply_customer_filter(stmt, Product.customer_id, ctx, READ)
    if args.get("customer_id") is not None:
        stmt = stmt.where(
            Product.customer_id == resolve_target_customer(ctx, READ, args["customer_id"])
        )
    if args.get("category_id") is not None:
        if args.get("include_subcategories"):
            ids = categories.category_and_descendant_ids(args["category_id"])
            stmt = stmt.where(Product.category_id.in_(ids))
        else:
            stmt = stmt.where(Product.category_id == args["category_id"])
    if args.get("tracking_type"):
        stmt = stmt.where(Product.tracking_type == args["tracking_type"])
    if args.get("is_active") is not None:
        stmt = stmt.where(Product.is_active.is_(args["is_active"]))
    if args.get("q"):
        pattern = like_pattern(args["q"])
        stmt = stmt.where(
            sa.or_(
                *(
                    column.ilike(pattern, escape="\\")
                    for column in (
                        Product.sku,
                        Product.name,
                        Product.brand,
                        Product.model,
                        Product.internal_code,
                    )
                )
            )
        )
    total = int(
        db.session.scalar(sa.select(sa.func.count()).select_from(stmt.order_by(None).subquery()))
        or 0
    )
    page, page_size = args["page"], args["page_size"]
    rows = (
        db.session.execute(
            stmt.order_by(Product.name, Product.sku, Product.id)
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        .unique()
        .all()
    )
    return {
        "items": _decorate(rows),
        "page": page,
        "page_size": page_size,
        "total": total,
        "pages": -(-total // page_size) if total else 0,
    }


def get_product(ctx: AuthContext, product_id: uuid.UUID) -> Product:
    product = _get_meta(product_id)
    if product is None or not ctx.can_access(READ, product.customer_id):
        raise NotFoundError(PRODUCT_NOT_FOUND)
    return product


def create_product(ctx: AuthContext, data: dict[str, Any]) -> Product:
    customer_id = resolve_target_customer(ctx, "products.create", data.get("customer_id"))
    if customer_id is None:
        message = "Indique el cliente propietario del producto."
        raise ValidationError(message, details=_field_error("customer_id", message))
    if not ctx.can_access("products.create", customer_id):
        raise scope_violation()
    _active_customer(customer_id)
    categories.resolve_category_for_product(ctx, data.get("category_id"), customer_id)
    if _sku_taken(customer_id, data["sku"]):
        raise ConflictError(
            SKU_TAKEN, code="sku_already_exists", details=_field_error("sku", SKU_TAKEN)
        )
    if _internal_code_taken(customer_id, data.get("internal_code")):
        raise ConflictError(
            INTERNAL_CODE_TAKEN,
            code="internal_code_already_exists",
            details=_field_error("internal_code", INTERNAL_CODE_TAKEN),
        )
    values = {field: data.get(field) for field in UPDATABLE_FIELDS}
    values["tracking_type"] = data.get("tracking_type", "NONE")
    values["requires_expiration"] = bool(data.get("requires_expiration", False))
    _apply_measures(values, data)
    _check_tracking(values)
    product = Product(
        id=uuid.uuid4(),
        customer_id=customer_id,
        sku=data["sku"],
        is_active=True,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
        **values,
    )
    db.session.add(product)
    db.session.commit()
    EventStore.record(
        EVENT_CREATED,
        actor_user_id=ctx.user_id,
        customer_id=customer_id,
        payload=_snapshot(product),
    )
    return get_product(ctx, product.id)


def update_product(ctx: AuthContext, product_id: uuid.UUID, data: dict[str, Any]) -> Product:
    product = lock_product(ctx, "products.update", product_id)
    changes = {
        field: data[field]
        for field in UPDATABLE_FIELDS
        if field in data and getattr(product, field) != data[field]
    }
    if not changes:
        db.session.rollback()
        return get_product(ctx, product_id)
    if "category_id" in changes:
        categories.resolve_category_for_product(ctx, changes["category_id"], product.customer_id)
    if "internal_code" in changes and _internal_code_taken(
        product.customer_id, changes["internal_code"], product.id
    ):
        raise ConflictError(
            INTERNAL_CODE_TAKEN,
            code="internal_code_already_exists",
            details=_field_error("internal_code", INTERNAL_CODE_TAKEN),
        )
    if "tracking_type" in changes and _has_tracking_records(product.id):
        raise ConflictError(
            TRACKING_LOCKED,
            code="tracking_type_locked",
            details=_field_error("tracking_type", TRACKING_LOCKED),
        )
    values = {field: getattr(product, field) for field in UPDATABLE_FIELDS}
    values.update(changes)
    if any(d in changes for d in DIMENSIONS) or "volume_m3" in changes:
        _apply_measures(values, changes)
    _check_tracking(values)
    for field in UPDATABLE_FIELDS:
        if getattr(product, field) != values[field]:
            changes[field] = values[field]
            setattr(product, field, values[field])
    product.updated_by_id = ctx.user_id
    db.session.commit()
    EventStore.record(
        EVENT_UPDATED,
        actor_user_id=ctx.user_id,
        customer_id=product.customer_id,
        payload={**_snapshot(product), "changes": _jsonable(changes)},
    )
    return get_product(ctx, product_id)


def set_product_active(ctx: AuthContext, product_id: uuid.UUID, active: bool) -> Product:
    product = lock_product(ctx, "products.disable", product_id)
    if product.is_active == active:
        db.session.rollback()
        return get_product(ctx, product_id)
    if active:
        _active_customer(product.customer_id)
    product.is_active = active
    product.updated_by_id = ctx.user_id
    db.session.commit()
    EventStore.record(
        EVENT_ENABLED if active else EVENT_DISABLED,
        actor_user_id=ctx.user_id,
        customer_id=product.customer_id,
        payload=_snapshot(product),
    )
    return get_product(ctx, product_id)


def transfer_owner(ctx: AuthContext, product_id: uuid.UUID, data: dict[str, Any]) -> Product:
    """Controlled ownership change: global scope, reason, no conflicts in the target customer.

    Identifiers, lots and serials follow the product through ``ON UPDATE CASCADE`` in the same
    transaction. A customer-specific category of the previous owner is replaced (or cleared).
    """
    if not (ctx.is_internal and ctx.has_global("products.transfer_owner")):
        raise ForbiddenError(
            "Transferir productos entre clientes requiere alcance global.",
            code="transfer_requires_global_scope",
        )
    product = lock_product(ctx, "products.transfer_owner", product_id)
    if _has_operations(product.id):
        raise ConflictError(PRODUCT_HAS_OPERATIONS, code="product_has_operations")
    target_id = data["target_customer_id"]
    if target_id == product.customer_id:
        message = "El producto ya pertenece a ese cliente."
        raise ConflictError(
            message, code="same_owner", details=_field_error("target_customer_id", message)
        )
    _active_customer(target_id, "target_customer_id")
    if _sku_taken(target_id, product.sku):
        message = "El cliente destino ya tiene un producto con ese SKU."
        raise ConflictError(
            message, code="sku_already_exists", details=_field_error("target_customer_id", message)
        )
    if _internal_code_taken(target_id, product.internal_code):
        message = "El cliente destino ya tiene un producto con ese código interno."
        raise ConflictError(
            message,
            code="internal_code_already_exists",
            details=_field_error("target_customer_id", message),
        )
    clashes = list(
        db.session.scalars(
            sa.select(ProductIdentifier.value).where(
                ProductIdentifier.customer_id == target_id,
                ProductIdentifier.value.in_(
                    sa.select(ProductIdentifier.value).where(
                        ProductIdentifier.product_id == product.id
                    )
                ),
            )
        )
    )
    if clashes:
        raise ConflictError(
            "El cliente destino ya usa identificadores de este producto.",
            code="identifier_already_exists",
            details={"values": sorted(clashes)},
        )

    previous_owner = product.customer_id
    previous_category = product.category_id
    if "category_id" in data:
        categories.resolve_category_for_product(ctx, data["category_id"], target_id)
        new_category = data["category_id"]
    else:
        current = db.session.get(Category, product.category_id) if product.category_id else None
        new_category = current.id if current is not None and current.customer_id is None else None

    db.session.execute(sa.text("SELECT set_config('trace.allow_owner_transfer', 'on', true)"))
    product.customer_id = target_id
    product.category_id = new_category
    product.updated_by_id = ctx.user_id
    db.session.flush()
    db.session.execute(sa.text("SELECT set_config('trace.allow_owner_transfer', '', true)"))
    db.session.commit()
    payload = {
        **_snapshot(product),
        "previous_customer_id": previous_owner,
        "new_customer_id": target_id,
        "previous_category_id": previous_category,
        "new_category_id": new_category,
        "reason": data["reason"],
    }
    EventStore.record(
        EVENT_TRANSFERRED, actor_user_id=ctx.user_id, customer_id=target_id, payload=payload
    )
    EventStore.record(
        EVENT_TRANSFERRED, actor_user_id=ctx.user_id, customer_id=previous_owner, payload=payload
    )
    db.session.expire_all()
    return get_product(ctx, product_id)


# --------------------------------------------------------------------------- identifiers
GTIN_LENGTHS = {"EAN_13": 13, "EAN_8": 8, "UPC_A": 12, "GTIN_14": 14}
CODE_39_PATTERN = re.compile(r"^[0-9A-Z\-.$/+%]+$")
PRINTABLE_PATTERN = re.compile(r"^[!-~]+$")
_TOKEN_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # noqa: S105 - not a secret; no 0/O, 1/I


def gs1_check_digit_ok(digits: str) -> bool:
    """GS1 mod-10 check digit (EAN-8, UPC-A, EAN-13, GTIN-14)."""
    body, check = digits[:-1], int(digits[-1])
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def _random_token(prefix: str, length: int) -> str:
    return prefix + "".join(secrets.choice(_TOKEN_ALPHABET) for _ in range(length))


def _validate_barcode(barcode_format: str | None, value: str | None) -> str:
    if not barcode_format:
        message = "Indique el formato del código de barras."
        raise ValidationError(message, details=_field_error("barcode_format", message))
    if not value:
        message = "Ingrese el código de barras tal como figura en el producto."
        raise ValidationError(message, details=_field_error("value", message))
    if barcode_format in GTIN_LENGTHS:
        length = GTIN_LENGTHS[barcode_format]
        if not value.isdigit() or len(value) != length:
            message = f"Debe tener exactamente {length} dígitos."
            raise ValidationError(message, details=_field_error("value", message))
        if not gs1_check_digit_ok(value):
            message = "El dígito verificador no es válido."
            raise ValidationError(
                message, code="invalid_check_digit", details=_field_error("value", message)
            )
    elif barcode_format == "CODE_39":
        value = value.upper()
        if not CODE_39_PATTERN.match(value):
            message = "Code 39 admite solo A-Z, 0-9 y - . $ / + %."
            raise ValidationError(message, details=_field_error("value", message))
    elif not PRINTABLE_PATTERN.match(value):
        message = "Solo caracteres imprimibles, sin espacios."
        raise ValidationError(message, details=_field_error("value", message))
    return value


def _identifier_taken(customer_id: uuid.UUID, value: str) -> bool:
    return (
        db.session.scalar(
            sa.select(ProductIdentifier.id).where(
                ProductIdentifier.customer_id == customer_id, ProductIdentifier.value == value
            )
        )
        is not None
    )


def _generate_value(customer_id: uuid.UUID, prefix: str, length: int) -> str:
    for _ in range(10):
        value = _random_token(prefix, length)
        if not _identifier_taken(customer_id, value):
            return value
    raise ConflictError("No se pudo generar un identificador único. Reintente.")


def list_identifiers(
    ctx: AuthContext, product_id: uuid.UUID, args: dict[str, Any]
) -> list[ProductIdentifier]:
    get_product(ctx, product_id)
    stmt = sa.select(ProductIdentifier).where(ProductIdentifier.product_id == product_id)
    if args.get("is_active") is not None:
        stmt = stmt.where(ProductIdentifier.is_active.is_(args["is_active"]))
    stmt = stmt.order_by(
        ProductIdentifier.is_primary.desc(), ProductIdentifier.created_at, ProductIdentifier.id
    )
    return list(db.session.scalars(stmt).unique())


def create_identifier(
    ctx: AuthContext, product_id: uuid.UUID, data: dict[str, Any]
) -> ProductIdentifier:
    product = lock_product(ctx, "identifiers.manage", product_id)
    ensure_product_operable(product)
    kind = data["identifier_type"]
    value = data.get("value")
    barcode_format = data.get("barcode_format")
    if kind != "BARCODE" and barcode_format:
        message = "El formato solo aplica a códigos de barras."
        raise ValidationError(message, details=_field_error("barcode_format", message))
    if kind == "BARCODE":
        value = _validate_barcode(barcode_format, value)
    elif kind == "QR":
        if value:
            message = "El valor del QR lo genera TRACE y no contiene datos del producto."
            raise ValidationError(message, details=_field_error("value", message))
        value = _generate_value(product.customer_id, "TRC-", 16)
    elif value:
        if not PRINTABLE_PATTERN.match(value):
            message = "Solo caracteres imprimibles, sin espacios."
            raise ValidationError(message, details=_field_error("value", message))
    else:
        value = _generate_value(product.customer_id, "INT-", 10)
    if _identifier_taken(product.customer_id, value):
        raise ConflictError(
            IDENTIFIER_TAKEN,
            code="identifier_already_exists",
            details=_field_error("value", IDENTIFIER_TAKEN),
        )
    if data.get("is_primary"):
        db.session.execute(
            sa.update(ProductIdentifier)
            .where(ProductIdentifier.product_id == product.id, ProductIdentifier.is_primary)
            .values(is_primary=False)
        )
    identifier = ProductIdentifier(
        id=uuid.uuid4(),
        product_id=product.id,
        customer_id=product.customer_id,
        identifier_type=kind,
        barcode_format=barcode_format if kind == "BARCODE" else None,
        value=value,
        is_primary=bool(data.get("is_primary")),
        is_active=True,
        notes=data.get("notes"),
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    db.session.add(identifier)
    db.session.commit()
    EventStore.record(
        EVENT_IDENTIFIER_CREATED,
        actor_user_id=ctx.user_id,
        customer_id=identifier.customer_id,
        payload={
            "identifier_id": identifier.id,
            "product_id": product.id,
            "identifier_type": kind,
            "value": value,
        },
    )
    return db.session.get(ProductIdentifier, identifier.id)  # type: ignore[return-value]


def update_identifier(
    ctx: AuthContext, identifier_id: uuid.UUID, data: dict[str, Any]
) -> ProductIdentifier:
    identifier = db.session.get(ProductIdentifier, identifier_id)
    if identifier is None or not ctx.can_access(READ, identifier.customer_id):
        raise NotFoundError(IDENTIFIER_NOT_FOUND)
    lock_product(ctx, "identifiers.manage", identifier.product_id)
    identifier = db.session.scalar(
        sa.select(ProductIdentifier)
        .where(ProductIdentifier.id == identifier_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if data.get("is_active") is False and "is_primary" not in data:
        data = {**data, "is_primary": False}
    if data.get("is_primary") and data.get("is_active", identifier.is_active) is False:
        raise ConflictError(
            "Un identificador inactivo no puede ser el principal.",
            code="inactive_primary_identifier",
        )
    changes = {
        field: data[field]
        for field in ("is_primary", "is_active", "notes")
        if field in data and getattr(identifier, field) != data[field]
    }
    if not changes:
        db.session.rollback()
        return identifier
    if changes.get("is_primary"):
        db.session.execute(
            sa.update(ProductIdentifier)
            .where(
                ProductIdentifier.product_id == identifier.product_id,
                ProductIdentifier.is_primary,
                ProductIdentifier.id != identifier.id,
            )
            .values(is_primary=False)
        )
    for field, value in changes.items():
        setattr(identifier, field, value)
    identifier.updated_by_id = ctx.user_id
    db.session.commit()
    EventStore.record(
        EVENT_IDENTIFIER_UPDATED,
        actor_user_id=ctx.user_id,
        customer_id=identifier.customer_id,
        payload={"identifier_id": identifier_id, "changes": changes},
    )
    return db.session.get(ProductIdentifier, identifier_id)  # type: ignore[return-value]


# --------------------------------------------------------------------------- scanner lookup
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
LOOKUP_LIMIT = 20


def normalize_scanned_code(code: str) -> str:
    """Strip whitespace and control characters (keyboard-wedge scanners add CR/LF/TAB, GS1 FNC1
    arrives as GS ``\\x1d``)."""
    return _CONTROL_CHARS.sub("", code).strip()


def lookup(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    code = normalize_scanned_code(args["code"])
    if not code:
        message = "Ingrese un código."
        raise ValidationError(message, details=_field_error("code", message))
    upper = code.upper()
    customer_id = None
    if args.get("customer_id") is not None:
        customer_id = resolve_target_customer(ctx, READ, args["customer_id"])

    def scoped(stmt: Any, column: Any) -> Any:
        stmt = apply_customer_filter(stmt, column, ctx, READ)
        if customer_id is not None:
            stmt = stmt.where(column == customer_id)
        return stmt.limit(LOOKUP_LIMIT)

    matches: list[dict[str, Any]] = []
    identifiers = db.session.scalars(
        scoped(
            sa.select(ProductIdentifier).where(sa.func.upper(ProductIdentifier.value) == upper),
            ProductIdentifier.customer_id,
        )
    ).unique()
    for identifier in identifiers:
        matches.append(
            {"match_type": "identifier", "product": identifier.product, "identifier": identifier}
        )
    products = db.session.scalars(
        scoped(
            sa.select(Product).where(
                sa.or_(
                    sa.func.upper(Product.sku) == upper,
                    sa.func.upper(Product.internal_code) == upper,
                )
            ),
            Product.customer_id,
        )
    ).unique()
    for product in products:
        kind = "sku" if product.sku.upper() == upper else "internal_code"
        matches.append({"match_type": kind, "product": product})
    lots = db.session.scalars(
        scoped(sa.select(Lot).where(sa.func.upper(Lot.lot_code) == upper), Lot.customer_id)
    ).unique()
    for lot in lots:
        matches.append({"match_type": "lot", "product": lot.product, "lot": lot})
    serials = db.session.scalars(
        scoped(
            sa.select(Serial).where(sa.func.upper(Serial.serial_number) == upper),
            Serial.customer_id,
        )
    ).unique()
    for serial in serials:
        matches.append({"match_type": "serial", "product": serial.product, "serial": serial})
    for match in matches:
        match.setdefault("identifier", None)
        match.setdefault("lot", None)
        match.setdefault("serial", None)
    return {"code": code, "matches": matches}
