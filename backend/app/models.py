"""Model aggregator.

Import every module's ``models`` here so that SQLAlchemy metadata is fully populated and
Alembic autogenerate sees all tables. Owned by the database engineer.
"""

from app.modules.auth.models import AuthSession, LoginAttempt, RefreshToken
from app.modules.categories.models import Category
from app.modules.customers.models import Customer, CustomerContact
from app.modules.lots.models import Lot, Serial
from app.modules.products.models import Product, ProductIdentifier
from app.modules.users.models import Permission, Role, RolePermission, User, UserRole

__all__ = [
    "AuthSession",
    "Category",
    "Customer",
    "CustomerContact",
    "LoginAttempt",
    "Lot",
    "Permission",
    "Product",
    "ProductIdentifier",
    "RefreshToken",
    "Role",
    "RolePermission",
    "Serial",
    "User",
    "UserRole",
]
