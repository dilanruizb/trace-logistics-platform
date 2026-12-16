"""Idempotent demo seed: customers, users and role assignments (see Etapa 2 contract).

Roles and permissions are reference data created by the Alembic migration; this seed only
references them by name. Re-running it never duplicates rows and never overwrites existing
users (in particular, it does not reset their passwords).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TypedDict

import sqlalchemy as sa

from app.extensions import db
from app.modules.customers.models import Customer
from app.modules.users.models import Role, User, UserRole

ANDINA_TAX_ID = "30-71000001-1"
PLATA_TAX_ID = "30-71000002-9"

DEMO_CUSTOMERS: tuple[dict[str, str], ...] = (
    {"business_name": "Distribuidora Andina S.A.", "tax_identifier": ANDINA_TAX_ID},
    {"business_name": "Comercial del Plata S.R.L.", "tax_identifier": PLATA_TAX_ID},
)


class _DemoUser(TypedDict):
    email: str
    first_name: str
    last_name: str
    customer_tax_id: str | None  # None = internal user
    role: str
    role_scope_tax_id: str | None  # None = global role


DEMO_USERS: tuple[_DemoUser, ...] = (
    {
        "email": "admin@trace.local",
        "first_name": "Admin",
        "last_name": "TRACE",
        "customer_tax_id": None,
        "role": "SUPER_ADMIN",
        "role_scope_tax_id": None,
    },
    {
        "email": "supervisor@trace.local",
        "first_name": "Sofía",
        "last_name": "Supervisora",
        "customer_tax_id": None,
        "role": "SUPERVISOR",
        "role_scope_tax_id": None,
    },
    {
        "email": "operador@trace.local",
        "first_name": "Omar",
        "last_name": "Operador",
        "customer_tax_id": None,
        "role": "WAREHOUSE_OPERATOR",
        "role_scope_tax_id": ANDINA_TAX_ID,
    },
    {
        "email": "auditor@trace.local",
        "first_name": "Ana",
        "last_name": "Auditora",
        "customer_tax_id": None,
        "role": "AUDITOR",
        "role_scope_tax_id": None,
    },
    {
        "email": "cliente.andina@trace.local",
        "first_name": "Carla",
        "last_name": "Andina",
        "customer_tax_id": ANDINA_TAX_ID,
        "role": "CUSTOMER_USER",
        "role_scope_tax_id": ANDINA_TAX_ID,
    },
    {
        "email": "cliente.plata@trace.local",
        "first_name": "Pablo",
        "last_name": "Plata",
        "customer_tax_id": PLATA_TAX_ID,
        "role": "CUSTOMER_USER",
        "role_scope_tax_id": PLATA_TAX_ID,
    },
)


def _password_hasher() -> Callable[[str], str]:
    """Prefer the backend's ``hash_password`` (single argon2 policy); fall back to argon2-cffi."""
    try:
        from app.core.security.passwords import hash_password
    except ImportError:
        from argon2 import PasswordHasher

        return PasswordHasher().hash
    return hash_password


def seed_demo(password: str) -> dict[str, int]:
    """Create the demo customers, users and role assignments if missing, and commit.

    Idempotent: existing rows (matched by tax identifier, email and (user, role, scope)) are left
    untouched. Returns how many rows of each kind were created in this run.
    Raises ``RuntimeError`` if the reference roles are missing (migrations not applied).
    """
    if not password:
        raise ValueError("Se requiere una contraseña para los usuarios de demo.")

    hash_password = _password_hasher()
    created = {"customers": 0, "users": 0, "role_assignments": 0}
    session = db.session

    try:
        customers: dict[str, Customer] = {}
        for data in DEMO_CUSTOMERS:
            customer = session.scalar(
                sa.select(Customer).where(Customer.tax_identifier == data["tax_identifier"])
            )
            if customer is None:
                customer = Customer(**data, is_active=True)
                session.add(customer)
                created["customers"] += 1
            customers[data["tax_identifier"]] = customer
        session.flush()

        role_names = {spec["role"] for spec in DEMO_USERS}
        roles = {
            role.name: role
            for role in session.scalars(sa.select(Role).where(Role.name.in_(role_names)))
        }
        missing = role_names - roles.keys()
        if missing:
            raise RuntimeError(
                "Faltan roles de sistema (¿se aplicaron las migraciones?): "
                + ", ".join(sorted(missing))
            )

        for spec in DEMO_USERS:
            user = session.scalar(sa.select(User).where(User.email == spec["email"]))
            if user is None:
                owner_tax_id = spec["customer_tax_id"]
                user = User(
                    email=spec["email"],
                    password_hash=hash_password(password),
                    first_name=spec["first_name"],
                    last_name=spec["last_name"],
                    customer_id=customers[owner_tax_id].id if owner_tax_id else None,
                    is_active=True,
                    is_verified=True,
                )
                session.add(user)
                session.flush()
                created["users"] += 1

            role = roles[spec["role"]]
            scope_tax_id = spec["role_scope_tax_id"]
            scope_customer_id = customers[scope_tax_id].id if scope_tax_id else None
            exists = session.scalar(
                sa.select(UserRole.id).where(
                    UserRole.user_id == user.id,
                    UserRole.role_id == role.id,
                    UserRole.customer_id.is_not_distinct_from(scope_customer_id),
                )
            )
            if exists is None:
                session.add(
                    UserRole(user_id=user.id, role_id=role.id, customer_id=scope_customer_id)
                )
                created["role_assignments"] += 1

        session.commit()
    except Exception:
        session.rollback()
        raise
    return created
