"""Model aggregator.

Import every module's ``models`` here so that SQLAlchemy metadata is fully populated and
Alembic autogenerate sees all tables. Owned by the database engineer.
"""

from app.modules.auth.models import AuthSession, LoginAttempt, RefreshToken
from app.modules.categories.models import Category
from app.modules.customers.models import Customer, CustomerContact
from app.modules.inventory.models import (
    InventoryBalance,
    InventoryMovement,
    InventoryReservation,
    InventoryReservationAllocation,
    InventoryTransfer,
    InventoryTransferLine,
)
from app.modules.lots.models import Lot, Serial
from app.modules.products.models import Product, ProductIdentifier
from app.modules.receipts.models import (
    Receipt,
    ReceiptDiscrepancy,
    ReceiptEvidence,
    ReceiptLine,
    ReceiptLineSerial,
    ReceiptOrder,
    ReceiptOrderLine,
)
from app.modules.users.models import Permission, Role, RolePermission, User, UserRole
from app.modules.warehouses.models import Location, Warehouse

__all__ = [
    "AuthSession",
    "Category",
    "Customer",
    "CustomerContact",
    "InventoryBalance",
    "InventoryMovement",
    "InventoryReservation",
    "InventoryReservationAllocation",
    "InventoryTransfer",
    "InventoryTransferLine",
    "Location",
    "LoginAttempt",
    "Lot",
    "Permission",
    "Product",
    "ProductIdentifier",
    "Receipt",
    "ReceiptDiscrepancy",
    "ReceiptEvidence",
    "ReceiptLine",
    "ReceiptLineSerial",
    "ReceiptOrder",
    "ReceiptOrderLine",
    "RefreshToken",
    "Role",
    "RolePermission",
    "Serial",
    "User",
    "UserRole",
    "Warehouse",
]
