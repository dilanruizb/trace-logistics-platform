"""Carriers, their services, contacts and coverage (Etapa 6).

Carriers are master data of the logistics operator (not owned by a customer): there is no
``customer_id``. They are never deleted, only deactivated. ``code`` is immutable
(``trg_carriers_code_immutable``).

- a service belongs to one carrier; ``(id, carrier_id)`` is UNIQUE so that shipments and coverage
  can point to a service of *the same* carrier with a composite FK;
- at most one active primary contact per carrier (``uq_carrier_contacts_primary``);
- coverage rows are replaced as a whole by the service; ``postal_code_from`` / ``postal_code_to``
  are both set or both NULL and ordered.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models_base import AuditUserMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.extensions import db

INTEGRATION_TYPES = ("MANUAL", "API")
SERVICE_TYPES = ("STANDARD", "EXPRESS", "SAME_DAY", "FREIGHT", "PICKUP_POINT")
CARRIER_CODE_PATTERN = r"^[A-Z0-9][A-Z0-9_-]{1,19}$"


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Carrier(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    """Transport company. ``tracking_url_template`` contains the ``{tracking}`` placeholder."""

    __tablename__ = "carriers"
    __table_args__ = (
        sa.CheckConstraint(f"code ~ '{CARRIER_CODE_PATTERN}'", name="code_format"),
        sa.CheckConstraint("length(trim(name)) > 0", name="name_not_blank"),
        sa.CheckConstraint("country_code ~ '^[A-Z]{2}$'", name="country_code_format"),
        sa.CheckConstraint(
            _in("integration_type", INTEGRATION_TYPES), name="integration_type_valid"
        ),
        sa.CheckConstraint(
            "tracking_url_template IS NULL OR position('{tracking}' IN tracking_url_template) > 0",
            name="tracking_url_placeholder",
        ),
    )

    code: Mapped[str] = mapped_column(sa.String(20), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    trade_name: Mapped[str | None] = mapped_column(sa.String(200), nullable=True)
    tax_id: Mapped[str | None] = mapped_column(sa.String(30), nullable=True)
    email: Mapped[str | None] = mapped_column(sa.String(254), nullable=True)
    phone: Mapped[str | None] = mapped_column(sa.String(40), nullable=True)
    address: Mapped[str | None] = mapped_column(sa.String(300), nullable=True)
    city: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    province: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    country_code: Mapped[str] = mapped_column(
        sa.String(2), nullable=False, default="AR", server_default="AR"
    )
    website: Mapped[str | None] = mapped_column(sa.String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(sa.String(1000), nullable=True)
    integration_type: Mapped[str] = mapped_column(
        sa.String(10), nullable=False, default="MANUAL", server_default="MANUAL"
    )
    tracking_url_template: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=True, server_default=sa.text("true"), index=True
    )
    row_version: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("1")
    )

    __mapper_args__ = {"version_id_col": row_version}  # noqa: RUF012

    services: Mapped[list[CarrierService]] = relationship(
        back_populates="carrier",
        lazy="selectin",
        order_by="CarrierService.code",
        cascade="all, delete-orphan",
    )
    contacts: Mapped[list[CarrierContact]] = relationship(
        back_populates="carrier",
        lazy="selectin",
        order_by="CarrierContact.created_at, CarrierContact.id",
        cascade="all, delete-orphan",
    )
    coverage: Mapped[list[CarrierCoverage]] = relationship(
        back_populates="carrier",
        lazy="selectin",
        order_by="CarrierCoverage.country_code, CarrierCoverage.province, CarrierCoverage.id",
        cascade="all, delete-orphan",
        foreign_keys="CarrierCoverage.carrier_id",
    )

    def __repr__(self) -> str:
        return f"<Carrier {self.code}>"


class CarrierService(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    """Service offered by a carrier (never deleted: ``is_active``)."""

    __tablename__ = "carrier_services"
    __table_args__ = (
        sa.UniqueConstraint("id", "carrier_id", name="uq_carrier_services_id_carrier_id"),
        sa.UniqueConstraint("carrier_id", "code", name="uq_carrier_services_carrier_code"),
        sa.CheckConstraint("length(trim(code)) > 0", name="code_not_blank"),
        sa.CheckConstraint("length(trim(name)) > 0", name="name_not_blank"),
        sa.CheckConstraint(_in("service_type", SERVICE_TYPES), name="service_type_valid"),
        sa.CheckConstraint(
            "max_weight_kg IS NULL OR max_weight_kg > 0", name="max_weight_positive"
        ),
        sa.CheckConstraint(
            "max_packages IS NULL OR max_packages > 0", name="max_packages_positive"
        ),
    )

    carrier_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("carriers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(sa.String(20), nullable=False)
    name: Mapped[str] = mapped_column(sa.String(120), nullable=False)
    service_type: Mapped[str] = mapped_column(
        sa.String(12), nullable=False, default="STANDARD", server_default="STANDARD"
    )
    max_weight_kg: Mapped[Decimal | None] = mapped_column(sa.Numeric(10, 3), nullable=True)
    max_packages: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=True, server_default=sa.text("true")
    )

    carrier: Mapped[Carrier] = relationship(back_populates="services")


class CarrierContact(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    """Contact person. At most one active primary contact per carrier. Removed = inactive."""

    __tablename__ = "carrier_contacts"
    __table_args__ = (
        sa.CheckConstraint("length(trim(name)) > 0", name="name_not_blank"),
        sa.CheckConstraint("NOT is_primary OR is_active", name="primary_must_be_active"),
        sa.Index(
            "uq_carrier_contacts_primary",
            "carrier_id",
            unique=True,
            postgresql_where=sa.text("is_primary"),
        ),
    )

    carrier_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("carriers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    role: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    email: Mapped[str | None] = mapped_column(sa.String(254), nullable=True)
    phone: Mapped[str | None] = mapped_column(sa.String(40), nullable=True)
    is_primary: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=False, server_default=sa.text("false")
    )
    is_active: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=True, server_default=sa.text("true")
    )

    carrier: Mapped[Carrier] = relationship(back_populates="contacts")


class CarrierCoverage(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    """Area a carrier covers (country, optional province, optional postal range, optional service).

    ``province`` NULL = the whole country; ``service_id`` NULL = every service of the carrier.
    """

    __tablename__ = "carrier_coverage"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["service_id", "carrier_id"],
            ["carrier_services.id", "carrier_services.carrier_id"],
            name="fk_carrier_coverage_service_carrier",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("country_code ~ '^[A-Z]{2}$'", name="country_code_format"),
        sa.CheckConstraint(
            "(postal_code_from IS NULL) = (postal_code_to IS NULL) "
            "AND (postal_code_from IS NULL OR "
            "CASE WHEN postal_code_from ~ '^[0-9]+$' AND postal_code_to ~ '^[0-9]+$' "
            "THEN postal_code_from::numeric <= postal_code_to::numeric "
            "ELSE postal_code_from <= postal_code_to END)",
            name="postal_range_coherent",
        ),
        sa.CheckConstraint(
            "postal_code_from IS NULL OR (length(trim(postal_code_from)) > 0 "
            "AND length(trim(postal_code_to)) > 0)",
            name="postal_codes_not_blank",
        ),
    )

    carrier_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("carriers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    country_code: Mapped[str] = mapped_column(
        sa.String(2), nullable=False, default="AR", server_default="AR"
    )
    province: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    postal_code_from: Mapped[str | None] = mapped_column(sa.String(12), nullable=True)
    postal_code_to: Mapped[str | None] = mapped_column(sa.String(12), nullable=True)
    service_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True, index=True)

    carrier: Mapped[Carrier] = relationship(back_populates="coverage", foreign_keys=[carrier_id])
    service = relationship(
        "CarrierService",
        lazy="selectin",
        viewonly=True,
        primaryjoin="CarrierCoverage.service_id == CarrierService.id",
        foreign_keys=[service_id],
    )
