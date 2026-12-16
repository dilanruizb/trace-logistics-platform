"""Model aggregator.

Import every module's ``models`` here so that SQLAlchemy metadata is fully populated and
Alembic autogenerate sees all tables. Owned by the database engineer.
"""

from app.modules.auth.models import AuthSession, LoginAttempt, RefreshToken
from app.modules.customers.models import Customer
from app.modules.users.models import Permission, Role, RolePermission, User, UserRole

__all__ = [
    "AuthSession",
    "Customer",
    "LoginAttempt",
    "Permission",
    "RefreshToken",
    "Role",
    "RolePermission",
    "User",
    "UserRole",
]
