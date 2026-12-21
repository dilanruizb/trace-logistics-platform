"""Model aggregator.

Import every module's ``models`` here so that SQLAlchemy metadata is fully populated and
Alembic autogenerate sees all tables. Owned by the database engineer.
"""

from app.modules.approvals.models import ApprovalPolicy, RequestApproval
from app.modules.audit.models import AuditLog, AuditPublication
from app.modules.auth.models import AuthSession, LoginAttempt, RefreshToken
from app.modules.carriers.models import (
    Carrier,
    CarrierContact,
    CarrierCoverage,
    CarrierService,
)
from app.modules.categories.models import Category
from app.modules.customers.models import Customer, CustomerContact
from app.modules.deliveries.models import (
    DeliveryAttempt,
    DeliveryAttemptItem,
    DeliveryEvidence,
    DeliveryReschedule,
)
from app.modules.incidents.models import (
    Incident,
    IncidentComment,
    IncidentEvent,
    IncidentEvidence,
    IncidentResolution,
    IncidentType,
)
from app.modules.integrations.models import IntegrationDelivery, IntegrationEndpoint
from app.modules.inventory.models import (
    InventoryBalance,
    InventoryMovement,
    InventoryReservation,
    InventoryReservationAllocation,
    InventoryTransfer,
    InventoryTransferLine,
)
from app.modules.lots.models import Lot, Serial
from app.modules.notifications.models import (
    Notification,
    NotificationDelivery,
    NotificationOutbox,
    NotificationPreference,
)
from app.modules.orders.models import (
    OperationRequest,
    OperationRequestLine,
    Order,
    OrderEvent,
    OrderLine,
    RequestAttachment,
)
from app.modules.picking.models import PickingDifference, PickingLine, PickingOrder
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
from app.modules.reports.models import ReportExport
from app.modules.shipments.models import (
    Dispatch,
    DispatchDocument,
    Shipment,
    ShipmentItem,
    ShipmentPackage,
    ShipmentTrackingEvent,
)
from app.modules.users.models import Permission, Role, RolePermission, User, UserRole
from app.modules.warehouses.models import Location, Warehouse

__all__ = [
    "ApprovalPolicy",
    "AuditLog",
    "AuditPublication",
    "AuthSession",
    "Carrier",
    "CarrierContact",
    "CarrierCoverage",
    "CarrierService",
    "Category",
    "Customer",
    "CustomerContact",
    "DeliveryAttempt",
    "DeliveryAttemptItem",
    "DeliveryEvidence",
    "DeliveryReschedule",
    "Dispatch",
    "DispatchDocument",
    "Incident",
    "IncidentComment",
    "IncidentEvent",
    "IncidentEvidence",
    "IncidentResolution",
    "IncidentType",
    "IntegrationDelivery",
    "IntegrationEndpoint",
    "InventoryBalance",
    "InventoryMovement",
    "InventoryReservation",
    "InventoryReservationAllocation",
    "InventoryTransfer",
    "InventoryTransferLine",
    "Location",
    "LoginAttempt",
    "Lot",
    "Notification",
    "NotificationDelivery",
    "NotificationOutbox",
    "NotificationPreference",
    "OperationRequest",
    "OperationRequestLine",
    "Order",
    "OrderEvent",
    "OrderLine",
    "Permission",
    "PickingDifference",
    "PickingLine",
    "PickingOrder",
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
    "ReportExport",
    "RequestApproval",
    "RequestAttachment",
    "Role",
    "RolePermission",
    "Serial",
    "Shipment",
    "ShipmentItem",
    "ShipmentPackage",
    "ShipmentTrackingEvent",
    "User",
    "UserRole",
    "Warehouse",
]
