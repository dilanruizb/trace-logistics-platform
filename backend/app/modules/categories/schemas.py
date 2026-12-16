"""Category schemas."""

from __future__ import annotations

import marshmallow as ma

from app.core.schemas import (
    AuditFieldsSchema,
    InputSchema,
    NullableText,
    PageQuerySchema,
    TrimmedString,
    page_schema,
)

NAME = ma.validate.Length(min=1, max=120)
DESCRIPTION = ma.validate.Length(max=500)


class CategoryCreateSchema(InputSchema):
    name = TrimmedString(required=True, validate=NAME)
    description = NullableText(validate=DESCRIPTION)
    parent_id = ma.fields.UUID(allow_none=True)
    customer_id = ma.fields.UUID(
        allow_none=True,
        metadata={"description": "null = categoría general (requiere alcance global)."},
    )


class CategoryUpdateSchema(InputSchema):
    """The scope (customer_id) of a category never changes."""

    name = TrimmedString(validate=NAME)
    description = NullableText(validate=DESCRIPTION)
    parent_id = ma.fields.UUID(allow_none=True)


class CategoryListQuerySchema(PageQuerySchema):
    q = TrimmedString(validate=ma.validate.Length(max=100))
    customer_id = ma.fields.UUID()
    scope = ma.fields.String(
        load_default="all", validate=ma.validate.OneOf(("all", "general", "customer"))
    )
    parent_id = ma.fields.UUID()
    root_only = ma.fields.Boolean()
    is_active = ma.fields.Boolean()


class CategoryTreeQuerySchema(InputSchema):
    customer_id = ma.fields.UUID()
    is_active = ma.fields.Boolean()


class CategorySchema(AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    customer_id = ma.fields.UUID(allow_none=True, required=True)
    customer_name = ma.fields.Function(
        lambda c: c.customer.business_name if c.customer else None, required=True
    )
    parent_id = ma.fields.UUID(allow_none=True, required=True)
    parent_name = ma.fields.Function(lambda c: c.parent.name if c.parent else None, required=True)
    name = ma.fields.String(required=True)
    description = ma.fields.String(allow_none=True, required=True)
    path = ma.fields.String(required=True)
    depth = ma.fields.Integer(required=True)
    children_count = ma.fields.Integer(required=True)
    is_active = ma.fields.Boolean(required=True)


class CategoryNodeSchema(CategorySchema):
    children = ma.fields.List(ma.fields.Nested(lambda: CategoryNodeSchema()), required=True)


CategoryPageSchema = page_schema(CategorySchema, "CategoryPage")
