"""Warehouses and their location hierarchy (Etapa 4).

Warehouses are operator master data (not owned by a customer). Locations form a tree inside a single
warehouse: the parent of a location always belongs to the same warehouse (composite FK
``(parent_id, warehouse_id) -> locations(id, warehouse_id)``). PostgreSQL triggers enforce the type
hierarchy (ZONE < AISLE < SHELF/RACK < LEVEL < POSITION; SPECIAL under the warehouse or a ZONE),
the ``full_code`` derivation and the immutability of the structural columns.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models_base import AuditUserMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.extensions import db

LOCATION_TYPES = ("ZONE", "AISLE", "SHELF", "RACK", "LEVEL", "POSITION", "SPECIAL")
STORABLE_LOCATION_TYPES = ("POSITION", "SPECIAL")
SPECIAL_PURPOSES = ("RECEIVING", "INSPECTION", "QUARANTINE", "DAMAGED", "DISPATCH", "RETURNS")

WAREHOUSE_CODE_PATTERN = r"^[A-Z0-9][A-Z0-9_-]{1,19}$"
LOCATION_CODE_PATTERN = r"^[A-Z0-9][A-Z0-9_-]{0,19}$"


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Warehouse(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    """Physical warehouse. Master data: deactivated with ``is_active``; the code never changes."""

    __tablename__ = "warehouses"
    __table_args__ = (
        sa.CheckConstraint(f"code ~ '{WAREHOUSE_CODE_PATTERN}'", name="code_format"),
        sa.CheckConstraint("length(trim(name)) > 0", name="name_not_blank"),
        sa.CheckConstraint("country_code ~ '^[A-Z]{2}$'", name="country_code_format"),
        sa.CheckConstraint("jsonb_typeof(settings) = 'object'", name="settings_is_object"),
    )

    code: Mapped[str] = mapped_column(sa.String(20), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(sa.String(200), nullable=False, index=True)
    address: Mapped[str | None] = mapped_column(sa.String(300), nullable=True)
    city: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    province: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    country_code: Mapped[str] = mapped_column(
        sa.String(2), nullable=False, default="AR", server_default="AR"
    )
    is_active: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=True, server_default=sa.text("true")
    )
    settings: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa.text("'{}'::jsonb")
    )

    def __repr__(self) -> str:
        return f"<Warehouse {self.id} {self.code}>"


class Location(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    """Node of the location tree of a warehouse. Only POSITION and SPECIAL hold stock.

    ``full_code`` = ``<parent full_code or warehouse code>/<code>`` (computed by the service and
    verified by the trigger). ``warehouse_id``, ``parent_id``, ``location_type``,
    ``special_purpose``, ``code`` and ``full_code`` are immutable once created.
    """

    __tablename__ = "locations"
    __table_args__ = (
        sa.UniqueConstraint("id", "warehouse_id", name="uq_locations_id_warehouse_id"),
        sa.UniqueConstraint("warehouse_id", "full_code", name="uq_locations_warehouse_full_code"),
        sa.ForeignKeyConstraint(
            ["parent_id", "warehouse_id"],
            ["locations.id", "locations.warehouse_id"],
            name="fk_locations_parent_same_warehouse",
            ondelete="RESTRICT",
        ),
        sa.Index(
            "uq_locations_sibling_code",
            "warehouse_id",
            "parent_id",
            "code",
            unique=True,
            postgresql_where=sa.text("parent_id IS NOT NULL"),
        ),
        sa.Index(
            "uq_locations_root_code",
            "warehouse_id",
            "code",
            unique=True,
            postgresql_where=sa.text("parent_id IS NULL"),
        ),
        sa.CheckConstraint(f"code ~ '{LOCATION_CODE_PATTERN}'", name="code_format"),
        sa.CheckConstraint("parent_id IS NULL OR parent_id <> id", name="not_own_parent"),
        sa.CheckConstraint(_in("location_type", LOCATION_TYPES), name="location_type_valid"),
        sa.CheckConstraint(
            "special_purpose IS NULL OR " + _in("special_purpose", SPECIAL_PURPOSES),
            name="special_purpose_valid",
        ),
        sa.CheckConstraint(
            "(special_purpose IS NOT NULL) = (location_type = 'SPECIAL')",
            name="special_purpose_only_special",
        ),
        sa.CheckConstraint(
            "is_storable = (" + _in("location_type", STORABLE_LOCATION_TYPES) + ")",
            name="storable_matches_type",
        ),
        sa.CheckConstraint("name IS NULL OR length(trim(name)) > 0", name="name_not_blank"),
        sa.CheckConstraint("max_units IS NULL OR max_units > 0", name="max_units_positive"),
        sa.CheckConstraint(
            "max_weight_kg IS NULL OR max_weight_kg > 0", name="max_weight_positive"
        ),
        sa.CheckConstraint(
            "max_volume_m3 IS NULL OR max_volume_m3 > 0", name="max_volume_positive"
        ),
    )

    warehouse_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("warehouses.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, index=True)
    location_type: Mapped[str] = mapped_column(sa.String(10), nullable=False)
    special_purpose: Mapped[str | None] = mapped_column(sa.String(12), nullable=True)
    code: Mapped[str] = mapped_column(sa.String(20), nullable=False)
    full_code: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    name: Mapped[str | None] = mapped_column(sa.String(200), nullable=True)
    is_storable: Mapped[bool] = mapped_column(sa.Boolean, nullable=False)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    max_units: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 3), nullable=True)
    max_weight_kg: Mapped[Decimal | None] = mapped_column(sa.Numeric(14, 3), nullable=True)
    max_volume_m3: Mapped[Decimal | None] = mapped_column(sa.Numeric(14, 6), nullable=True)
    # Blocking is per direction: inbound-blocked locations accept no receipts / incoming stock;
    # outbound-blocked ones contribute nothing to reservations and allow no issues from them.
    inbound_blocked: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=False, server_default=sa.text("false")
    )
    outbound_blocked: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=False, server_default=sa.text("false")
    )
    is_active: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=True, server_default=sa.text("true")
    )

    warehouse = relationship("Warehouse", lazy="selectin")
    customer = relationship("Customer", lazy="selectin")
    # Plain lazy load: a self-referential eager loader would walk the whole ancestor chain.
    parent = relationship(
        "Location",
        remote_side="Location.id",
        primaryjoin="Location.parent_id == Location.id",
        foreign_keys=[parent_id],
        viewonly=True,
        lazy="select",
    )

    def __repr__(self) -> str:
        return f"<Location {self.id} {self.full_code}>"
