"""Category rules: general vs per-customer scope, hierarchy without cycles, no duplicates.

- General categories (``customer_id`` NULL) are readable by anyone with ``products.read`` and are
  only managed with a **global** ``categories.manage`` scope (internal users).
- Customer categories follow the usual isolation: outside the scope -> 404 (read) / 403 (write).
- The same rules are enforced again by ``trg_product_categories_hierarchy`` in PostgreSQL.
"""

from __future__ import annotations

import uuid
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import aliased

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
from app.core.tenancy import (
    apply_customer_or_shared_filter,
    can_read_shared,
    resolve_target_customer,
    scope_violation,
)
from app.extensions import db
from app.modules.categories.models import MAX_CATEGORY_DEPTH, Category
from app.modules.customers.models import Customer

READ = "products.read"
MANAGE = "categories.manage"
CATEGORY_NOT_FOUND = "La categoría no existe."

EVENT_CREATED = "category.created"
EVENT_UPDATED = "category.updated"
EVENT_DISABLED = "category.disabled"
EVENT_ENABLED = "category.enabled"

NAME_TAKEN = "Ya existe una categoría con ese nombre en el mismo nivel."
CYCLE = "La categoría no puede quedar debajo de sí misma ni de una subcategoría propia."
SCOPE_MISMATCH = (
    "La categoría padre pertenece a otro ámbito: una categoría de cliente solo puede colgar de una "
    "general o de otra del mismo cliente, y una general solo de otra general."
)
TOO_DEEP = f"La jerarquía admite como máximo {MAX_CATEGORY_DEPTH} niveles."

register_constraint_error(
    "uq_product_categories_scope_parent_name",
    409,
    "category_name_already_exists",
    NAME_TAKEN,
    field="name",
)
register_constraint_error(
    "trg_product_categories_cycle", 409, "category_cycle", CYCLE, field="parent_id"
)
register_constraint_error(
    "ck_product_categories_not_own_parent", 409, "category_cycle", CYCLE, field="parent_id"
)
register_constraint_error(
    "trg_product_categories_scope",
    422,
    "category_scope_mismatch",
    SCOPE_MISMATCH,
    field="parent_id",
)
register_constraint_error(
    "trg_product_categories_scope_immutable",
    409,
    "conflict",
    "El ámbito de una categoría no puede cambiar.",
)
register_constraint_error(
    "trg_product_categories_depth", 422, "category_too_deep", TOO_DEEP, field="parent_id"
)
register_constraint_error(
    "ck_product_categories_name_not_blank",
    422,
    "validation_error",
    "El nombre no puede estar vacío.",
    field="name",
)


# --------------------------------------------------------------------------- helpers
def _paths_cte() -> Any:
    """Recursive CTE over every category: (id, path, depth)."""
    root = (
        sa.select(
            Category.id.label("id"),
            sa.cast(Category.name, sa.Text).label("path"),
            sa.literal(0).label("depth"),
        )
        .where(Category.parent_id.is_(None))
        .cte("category_paths", recursive=True)
    )
    child = aliased(Category)
    return root.union_all(
        sa.select(
            child.id,
            sa.cast(root.c.path + " / " + child.name, sa.Text),
            root.c.depth + 1,
        ).join(root, child.parent_id == root.c.id)
    )


def _children_count() -> Any:
    child = aliased(Category)
    return (
        sa.select(sa.func.count())
        .where(child.parent_id == Category.id)
        .correlate(Category)
        .scalar_subquery()
    )


def _select_with_meta() -> tuple[Any, Any]:
    paths = _paths_cte()
    stmt = sa.select(Category, paths.c.path, paths.c.depth, _children_count().label("cc")).join(
        paths, paths.c.id == Category.id
    )
    return stmt, paths


def _decorate(rows: Any) -> list[Category]:
    result = []
    for category, path, depth, children_count in rows:
        category.path = path
        category.depth = depth
        category.children_count = children_count
        result.append(category)
    return result


def _get_meta(category_id: uuid.UUID) -> Category | None:
    stmt, _ = _select_with_meta()
    rows = db.session.execute(stmt.where(Category.id == category_id)).unique().all()
    decorated = _decorate(rows)
    return decorated[0] if decorated else None


def _depth_of(category_id: uuid.UUID) -> int:
    """0-based depth of a category."""
    paths = _paths_cte()
    return int(db.session.scalar(sa.select(paths.c.depth).where(paths.c.id == category_id)) or 0)


def _subtree_ids(category_id: uuid.UUID) -> tuple[set[uuid.UUID], int]:
    """(ids of the category and all its descendants, height of that subtree in levels)."""
    base = (
        sa.select(Category.id.label("id"), sa.literal(1).label("lvl"))
        .where(Category.id == category_id)
        .cte("subtree", recursive=True)
    )
    child = aliased(Category)
    tree = base.union_all(
        sa.select(child.id, base.c.lvl + 1).join(base, child.parent_id == base.c.id)
    )
    rows = db.session.execute(sa.select(tree.c.id, tree.c.lvl)).all()
    return {r.id for r in rows}, max((r.lvl for r in rows), default=1)


def _lock_hierarchy() -> None:
    """Serialize hierarchy changes (same advisory lock as the trigger), taken **before** any row
    lock so concurrent moves queue up instead of deadlocking on the parent's foreign key check."""
    db.session.execute(
        sa.text("SELECT pg_advisory_xact_lock(hashtext('product_categories_hierarchy'))")
    )


def ensure_can_manage(ctx: AuthContext, customer_id: uuid.UUID | None) -> None:
    """Write access to a category scope (403 if readable but not manageable)."""
    if customer_id is None:
        if not (ctx.is_internal and ctx.has_global(MANAGE)):
            raise ForbiddenError(
                "Administrar categorías generales requiere alcance global.",
                code="general_category_requires_global_scope",
            )
        return
    if not ctx.can_access(MANAGE, customer_id):
        raise scope_violation()


def _visible(ctx: AuthContext, category: Category | None) -> Category:
    if category is None or not can_read_shared(ctx, READ, category.customer_id):
        raise NotFoundError(CATEGORY_NOT_FOUND)
    return category


def _lock(ctx: AuthContext, category_id: uuid.UUID) -> Category:
    category = db.session.scalar(
        sa.select(Category)
        .where(Category.id == category_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    category = _visible(ctx, category)
    ensure_can_manage(ctx, category.customer_id)
    return category


def _resolve_parent(
    ctx: AuthContext, parent_id: uuid.UUID | None, customer_id: uuid.UUID | None
) -> Category | None:
    if parent_id is None:
        return None
    parent = db.session.get(Category, parent_id)
    if parent is None or not can_read_shared(ctx, READ, parent.customer_id):
        raise ValidationError(
            "La categoría padre no existe.",
            details={"errors": {"json": {"parent_id": ["La categoría padre no existe."]}}},
        )
    if not parent.is_active:
        raise ConflictError(
            "La categoría padre está inactiva.",
            code="parent_category_inactive",
            details={"errors": {"json": {"parent_id": ["La categoría padre está inactiva."]}}},
        )
    if parent.customer_id is not None and parent.customer_id != customer_id:
        raise ValidationError(
            SCOPE_MISMATCH,
            code="category_scope_mismatch",
            details={"errors": {"json": {"parent_id": [SCOPE_MISMATCH]}}},
        )
    return parent


def _ensure_unique_name(
    customer_id: uuid.UUID | None,
    parent_id: uuid.UUID | None,
    name: str,
    exclude: uuid.UUID | None = None,
) -> None:
    stmt = sa.select(Category.id).where(
        Category.customer_id.is_not_distinct_from(customer_id),
        Category.parent_id.is_not_distinct_from(parent_id),
        sa.func.lower(Category.name) == name.lower(),
    )
    if exclude is not None:
        stmt = stmt.where(Category.id != exclude)
    if db.session.scalar(stmt) is not None:
        raise ConflictError(
            NAME_TAKEN,
            code="category_name_already_exists",
            details={"errors": {"json": {"name": [NAME_TAKEN]}}},
        )


def _too_deep() -> ValidationError:
    return ValidationError(
        TOO_DEEP, code="category_too_deep", details={"errors": {"json": {"parent_id": [TOO_DEEP]}}}
    )


def _ensure_customer_active(customer_id: uuid.UUID | None) -> None:
    if customer_id is None:
        return
    active = db.session.scalar(sa.select(Customer.is_active).where(Customer.id == customer_id))
    if active is None:
        raise NotFoundError("El cliente no existe.")
    if not active:
        raise ConflictError("El cliente está inactivo.", code="customer_inactive")


def _snapshot(category: Category) -> dict[str, Any]:
    return {
        "category_id": category.id,
        "name": category.name,
        "parent_id": category.parent_id,
        "scope": "general" if category.customer_id is None else "customer",
    }


# --------------------------------------------------------------------------- queries
def list_categories(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    stmt, paths = _select_with_meta()
    stmt = apply_customer_or_shared_filter(stmt, Category.customer_id, ctx, READ)
    scope = args.get("scope", "all")
    if args.get("customer_id") is not None:
        target = resolve_target_customer(ctx, READ, args["customer_id"])
        if scope == "customer":
            stmt = stmt.where(Category.customer_id == target)
        elif scope == "general":
            stmt = stmt.where(Category.customer_id.is_(None))
        else:
            stmt = stmt.where(
                sa.or_(Category.customer_id.is_(None), Category.customer_id == target)
            )
    elif scope == "general":
        stmt = stmt.where(Category.customer_id.is_(None))
    elif scope == "customer":
        stmt = stmt.where(Category.customer_id.is_not(None))
    if args.get("parent_id") is not None:
        stmt = stmt.where(Category.parent_id == args["parent_id"])
    if args.get("root_only"):
        stmt = stmt.where(Category.parent_id.is_(None))
    if args.get("is_active") is not None:
        stmt = stmt.where(Category.is_active.is_(args["is_active"]))
    if args.get("q"):
        pattern = like_pattern(args["q"])
        stmt = stmt.where(
            sa.or_(
                Category.name.ilike(pattern, escape="\\"),
                Category.description.ilike(pattern, escape="\\"),
            )
        )
    total = int(
        db.session.scalar(sa.select(sa.func.count()).select_from(stmt.order_by(None).subquery()))
        or 0
    )
    page, page_size = args["page"], args["page_size"]
    rows = (
        db.session.execute(
            stmt.order_by(sa.func.lower(paths.c.path), Category.id)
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


def category_tree(ctx: AuthContext, args: dict[str, Any]) -> list[Category]:
    stmt, paths = _select_with_meta()
    stmt = apply_customer_or_shared_filter(stmt, Category.customer_id, ctx, READ)
    if args.get("customer_id") is not None:
        target = resolve_target_customer(ctx, READ, args["customer_id"])
        stmt = stmt.where(sa.or_(Category.customer_id.is_(None), Category.customer_id == target))
    if args.get("is_active") is not None:
        stmt = stmt.where(Category.is_active.is_(args["is_active"]))
    nodes = _decorate(
        db.session.execute(stmt.order_by(sa.func.lower(paths.c.path), Category.id)).unique().all()
    )
    by_id = {node.id: node for node in nodes}
    roots: list[Category] = []
    for node in nodes:
        node.children = []
    for node in nodes:
        parent = by_id.get(node.parent_id) if node.parent_id else None
        (parent.children if parent is not None else roots).append(node)
    return roots


def get_category(ctx: AuthContext, category_id: uuid.UUID) -> Category:
    return _visible(ctx, _get_meta(category_id))


# --------------------------------------------------------------------------- commands
def create_category(ctx: AuthContext, data: dict[str, Any]) -> Category:
    if ctx.is_internal:
        customer_id = data.get("customer_id")
        if customer_id is not None:
            customer_id = resolve_target_customer(ctx, MANAGE, customer_id)
    else:
        customer_id = resolve_target_customer(ctx, MANAGE, data.get("customer_id"))
    ensure_can_manage(ctx, customer_id)
    _ensure_customer_active(customer_id)
    if data.get("parent_id") is not None:
        _lock_hierarchy()
    parent = _resolve_parent(ctx, data.get("parent_id"), customer_id)
    if parent is not None and _depth_of(parent.id) + 2 > MAX_CATEGORY_DEPTH:
        raise _too_deep()
    _ensure_unique_name(customer_id, data.get("parent_id"), data["name"])
    category = Category(
        id=uuid.uuid4(),
        customer_id=customer_id,
        parent_id=data.get("parent_id"),
        name=data["name"],
        description=data.get("description"),
        is_active=True,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    db.session.add(category)
    db.session.commit()
    EventStore.record(
        EVENT_CREATED,
        actor_user_id=ctx.user_id,
        customer_id=customer_id,
        payload=_snapshot(category),
    )
    return get_category(ctx, category.id)


def update_category(ctx: AuthContext, category_id: uuid.UUID, data: dict[str, Any]) -> Category:
    if "parent_id" in data:
        _visible(ctx, db.session.get(Category, category_id))  # 404 before taking the global lock
        _lock_hierarchy()
    category = _lock(ctx, category_id)
    changes: dict[str, Any] = {}
    for field in ("name", "description", "parent_id"):
        if field in data and getattr(category, field) != data[field]:
            changes[field] = data[field]
    if not changes:
        db.session.rollback()
        return get_category(ctx, category_id)

    parent_id = changes.get("parent_id", category.parent_id)
    if "parent_id" in changes:
        subtree, height = _subtree_ids(category.id)
        if parent_id is not None and parent_id in subtree:
            raise ConflictError(
                CYCLE, code="category_cycle", details={"errors": {"json": {"parent_id": [CYCLE]}}}
            )
        parent = _resolve_parent(ctx, parent_id, category.customer_id)
        parent_depth = _depth_of(parent.id) + 1 if parent is not None else 0
        if parent_depth + height > MAX_CATEGORY_DEPTH:
            raise _too_deep()
    if "name" in changes or "parent_id" in changes:
        _ensure_unique_name(
            category.customer_id, parent_id, changes.get("name", category.name), category.id
        )
    for field, value in changes.items():
        setattr(category, field, value)
    category.updated_by_id = ctx.user_id
    db.session.commit()
    EventStore.record(
        EVENT_UPDATED,
        actor_user_id=ctx.user_id,
        customer_id=category.customer_id,
        payload={"category_id": category_id, "changes": changes},
    )
    return get_category(ctx, category_id)


def set_category_active(ctx: AuthContext, category_id: uuid.UUID, active: bool) -> Category:
    category = _lock(ctx, category_id)
    if category.is_active == active:
        db.session.rollback()
        return get_category(ctx, category_id)
    if active and category.parent_id is not None:
        parent_active = db.session.scalar(
            sa.select(Category.is_active).where(Category.id == category.parent_id)
        )
        if not parent_active:
            raise ConflictError(
                "No se puede reactivar una categoría cuyo padre está inactivo.",
                code="parent_category_inactive",
            )
    if not active:
        has_active_children = db.session.scalar(
            sa.select(sa.exists().where(Category.parent_id == category.id, Category.is_active))
        )
        if has_active_children:
            raise ConflictError(
                "Desactive primero las subcategorías activas.",
                code="category_has_active_children",
            )
    category.is_active = active
    category.updated_by_id = ctx.user_id
    db.session.commit()
    EventStore.record(
        EVENT_ENABLED if active else EVENT_DISABLED,
        actor_user_id=ctx.user_id,
        customer_id=category.customer_id,
        payload={"category_id": category_id},
    )
    return get_category(ctx, category_id)


def resolve_category_for_product(
    ctx: AuthContext, category_id: uuid.UUID | None, customer_id: uuid.UUID
) -> Category | None:
    """Validate the category assigned to a product of ``customer_id`` (used by products)."""
    if category_id is None:
        return None
    category = db.session.get(Category, category_id)
    if category is None or not can_read_shared(ctx, READ, category.customer_id):
        raise ValidationError(
            "La categoría no existe.",
            details={"errors": {"json": {"category_id": ["La categoría no existe."]}}},
        )
    if category.customer_id is not None and category.customer_id != customer_id:
        message = "La categoría pertenece a otro cliente."
        raise ValidationError(
            message,
            code="category_scope_mismatch",
            details={"errors": {"json": {"category_id": [message]}}},
        )
    if not category.is_active:
        message = "La categoría está inactiva."
        raise ConflictError(
            message,
            code="category_inactive",
            details={"errors": {"json": {"category_id": [message]}}},
        )
    return category


def category_and_descendant_ids(category_id: uuid.UUID) -> set[uuid.UUID]:
    return _subtree_ids(category_id)[0]
