"""Approval policies and approval decisions of operation requests (Etapa 5).

- ``approval_policies``: operator configuration (``customer_id`` NULL = default for every customer,
  ``request_type`` NULL = every type). At most one *active* policy per (customer, type) scope: a
  partial unique index with ``NULLS NOT DISTINCT`` (``uq_approval_policies_active_scope``). The
  migration seeds the global default (requires 1 approval, no self-approval).
- ``request_approvals``: one row per decision on a request version. Immutable (trigger
  ``trg_request_approvals_immutable``): withdrawn versions keep their decisions in the history, they
  just stop counting because the request ``version`` moves on. An approver decides a version once
  (``uq_request_approvals_once_per_version``, ``NULLS NOT DISTINCT`` so the system approval
  ``approver_id IS NULL`` is also recorded once per version).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models_base import AuditUserMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.extensions import db

REQUEST_TYPES = ("DISPATCH", "PICKUP", "INBOUND")
APPROVAL_DECISIONS = ("APPROVED", "REJECTED", "AUTO_APPROVED")
MAX_REQUIRED_APPROVALS = 3


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class ApprovalPolicy(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    """Approval rule applied when a request is submitted (most specific active one wins)."""

    __tablename__ = "approval_policies"
    __table_args__ = (
        sa.Index(
            "uq_approval_policies_active_scope",
            "customer_id",
            "request_type",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=sa.text("is_active"),
        ),
        sa.CheckConstraint(
            "request_type IS NULL OR " + _in("request_type", REQUEST_TYPES),
            name="request_type_valid",
        ),
        sa.CheckConstraint(
            f"required_approvals BETWEEN 1 AND {MAX_REQUIRED_APPROVALS}",
            name="required_approvals_range",
        ),
    )

    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    request_type: Mapped[str | None] = mapped_column(sa.String(10), nullable=True)
    requires_approval: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=True, server_default=sa.text("true")
    )
    required_approvals: Mapped[int] = mapped_column(
        sa.SmallInteger, nullable=False, default=1, server_default=sa.text("1")
    )
    allow_self_approval: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=False, server_default=sa.text("false")
    )
    is_active: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=True, server_default=sa.text("true")
    )

    customer = relationship("Customer", lazy="selectin")


class RequestApproval(UUIDPrimaryKeyMixin, db.Model):
    """Decision of an approver (or the system) on a version of an operation request. Immutable.

    ``approver_id`` NULL = the system (only for ``AUTO_APPROVED``). ``approved_lines`` is the JSON
    array ``[{"line_id", "approved_quantity"}]`` sent by the approver (NULL = everything as
    requested); never present on a rejection.
    """

    __tablename__ = "request_approvals"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["request_id", "customer_id"],
            ["operation_requests.id", "operation_requests.customer_id"],
            name="fk_request_approvals_request_owner",
            ondelete="RESTRICT",
        ),
        sa.Index(
            "uq_request_approvals_once_per_version",
            "request_id",
            "request_version",
            "approver_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
        sa.CheckConstraint(_in("decision", APPROVAL_DECISIONS), name="decision_valid"),
        sa.CheckConstraint("request_version >= 1", name="request_version_positive"),
        sa.CheckConstraint(
            "(decision = 'AUTO_APPROVED') = (approver_id IS NULL)", name="system_auto_approval"
        ),
        sa.CheckConstraint(
            "(decision = 'REJECTED') = (rejection_reason IS NOT NULL)",
            name="rejection_reason_coherent",
        ),
        sa.CheckConstraint(
            "rejection_reason IS NULL OR length(trim(rejection_reason)) > 0",
            name="rejection_reason_not_blank",
        ),
        sa.CheckConstraint(
            "approved_lines IS NULL OR "
            "(decision <> 'REJECTED' AND jsonb_typeof(approved_lines) = 'array')",
            name="approved_lines_valid",
        ),
    )

    request_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    request_version: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    # RESTRICT (not SET NULL): the row is immutable and NULL means "the system".
    approver_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    decision: Mapped[str] = mapped_column(sa.String(15), nullable=False)
    notes: Mapped[str | None] = mapped_column(sa.String(1000), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    approved_lines: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    decided_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )

    approver = relationship("User", foreign_keys=[approver_id], lazy="selectin")
    request = relationship(
        "OperationRequest",
        back_populates="approvals",
        foreign_keys=[request_id],
        primaryjoin="OperationRequest.id == RequestApproval.request_id",
    )
