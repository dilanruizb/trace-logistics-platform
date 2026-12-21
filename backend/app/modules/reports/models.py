"""Reports persistence: ``report_exports`` (append-only register of every CSV / XLSX export).

Etapa 10 (see ``docs/etapa10-reportes-contrato.md`` section 3). One row per export that was served;
covered by the generic ``trg_audit_report_exports`` trigger. ``customer_id`` is the customer the
export was forced / requested for (NULL = an internal user exported without a customer filter).
"""

from __future__ import annotations

import uuid
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models_base import CreatedAtMixin, UUIDPrimaryKeyMixin
from app.extensions import db

EXPORT_FORMATS = ("csv", "xlsx")


class ReportExport(UUIDPrimaryKeyMixin, CreatedAtMixin, db.Model):
    """One served export of a report. Append-only."""

    __tablename__ = "report_exports"
    __table_args__ = (
        sa.Index("ix_report_exports_user_created", "user_id", "created_at"),
        sa.Index("ix_report_exports_code_created", "report_code", "created_at"),
        sa.CheckConstraint("format IN ('csv', 'xlsx')", name="format_valid"),
        sa.CheckConstraint("row_count >= 0", name="row_count_not_negative"),
        sa.CheckConstraint("jsonb_typeof(filters) = 'object'", name="filters_is_object"),
        sa.CheckConstraint("length(trim(report_code)) > 0", name="report_code_not_blank"),
    )

    # RESTRICT (not SET NULL): the row is immutable.
    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    report_code: Mapped[str] = mapped_column(sa.String(50), nullable=False)
    format: Mapped[str] = mapped_column(sa.String(4), nullable=False)
    filters: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa.text("'{}'::jsonb")
    )
    row_count: Mapped[int] = mapped_column(sa.Integer, nullable=False)

    user = relationship("User", foreign_keys=[user_id], lazy="selectin")
