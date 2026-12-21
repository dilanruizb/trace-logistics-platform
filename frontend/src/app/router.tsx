import type { ReactNode } from "react"
import { createBrowserRouter, type RouteObject } from "react-router"

import { AuditPage } from "@/features/audit/audit-page"
import { ApprovalDecisionPage } from "@/features/approvals/approval-decision-page"
import { ApprovalsPage } from "@/features/approvals/approvals-page"
import { PoliciesPage } from "@/features/approvals/policies-page"
import { RequireInternal, RequirePermission } from "@/features/auth/can"
import { RolesPage } from "@/features/roles/roles-page"
import { IntegrationsPage } from "@/features/integrations/integrations-page"
import { NotificationPreferencesPage } from "@/features/notifications/preferences-page"
import { NotificationsPage } from "@/features/notifications/notifications-page"
import { LoginPage } from "@/features/auth/login-page"
import type { PermissionRequirement } from "@/features/auth/permissions"
import { ProtectedRoute } from "@/features/auth/protected-route"
import { CarrierDetailPage } from "@/features/carriers/carrier-detail-page"
import { CarriersPage } from "@/features/carriers/carriers-page"
import { CategoriesPage } from "@/features/categories/categories-page"
import { CustomerDetailPage } from "@/features/customers/customer-detail-page"
import { CustomersPage } from "@/features/customers/customers-page"
import { DiscrepanciesPage } from "@/features/discrepancies/discrepancies-page"
import { DeliveriesPage } from "@/features/deliveries/deliveries-page"
import { DeliveryDetailPage } from "@/features/deliveries/delivery-detail-page"
import { DispatchDetailPage } from "@/features/dispatches/dispatch-detail-page"
import { DispatchManifestPage } from "@/features/dispatches/dispatch-manifest-page"
import { DispatchesPage } from "@/features/dispatches/dispatches-page"
import { IncidentDetailPage } from "@/features/incidents/incident-detail-page"
import { IncidentTypesPage } from "@/features/incidents/incident-types-page"
import { IncidentsPage } from "@/features/incidents/incidents-page"
import { NewIncidentPage } from "@/features/incidents/new-incident-page"
import { LookupPage } from "@/features/identifiers/lookup-page"
import { InventoryPage } from "@/features/inventory/inventory-page"
import { LocationsPage } from "@/features/locations/locations-page"
import { LotsPage } from "@/features/lots/lots-page"
import { MovementDetailPage } from "@/features/movements/movement-detail-page"
import { MovementsPage } from "@/features/movements/movements-page"
import { OrderDetailPage } from "@/features/orders/order-detail-page"
import { OrdersPage } from "@/features/orders/orders-page"
import { PickingDetailPage } from "@/features/picking/picking-detail-page"
import { PickingDifferencesPage } from "@/features/picking/picking-differences-page"
import { PickingOrdersPage } from "@/features/picking/picking-orders-page"
import { ProductDetailPage } from "@/features/products/product-detail-page"
import { ProductsPage } from "@/features/products/products-page"
import { ReceiptOrderDetailPage } from "@/features/receipt-orders/receipt-order-detail-page"
import { ReceiptOrderFormPage } from "@/features/receipt-orders/receipt-order-form-page"
import { ReceiptOrdersPage } from "@/features/receipt-orders/receipt-orders-page"
import { ReceiptDetailPage } from "@/features/receipts/receipt-detail-page"
import { ReceiptsPage } from "@/features/receipts/receipts-page"
import { IndicatorsPage } from "@/features/reports/indicators-page"
import { PortalPage } from "@/features/reports/portal-page"
import { ReportCatalogPage } from "@/features/reports/report-catalog-page"
import { ReportViewerPage } from "@/features/reports/report-viewer-page"
import { RegisterReceiptPage } from "@/features/receipts/register-receipt-page"
import { RequestDetailPage } from "@/features/requests/request-detail-page"
import { RequestFormPage } from "@/features/requests/request-form-page"
import { RequestsPage } from "@/features/requests/requests-page"
import { ReservationDetailPage } from "@/features/reservations/reservation-detail-page"
import { ReservationsPage } from "@/features/reservations/reservations-page"
import { SerialsPage } from "@/features/serials/serials-page"
import { ShipmentDetailPage } from "@/features/shipments/shipment-detail-page"
import { ShipmentsPage } from "@/features/shipments/shipments-page"
import { TrackingLookupPage } from "@/features/shipments/tracking-lookup-page"
import { TimelinePage } from "@/features/traceability/timeline-page"
import { TraceabilityPage } from "@/features/traceability/traceability-page"
import {
  LotTrajectoryPage,
  ProductTrajectoryPage,
  SerialTrajectoryPage,
} from "@/features/traceability/trajectory-page"
import { TransferDetailPage } from "@/features/transfers/transfer-detail-page"
import { TransferFormPage } from "@/features/transfers/transfer-form-page"
import { TransfersPage } from "@/features/transfers/transfers-page"
import { UsersPage } from "@/features/users/users-page"
import { WarehouseDetailPage } from "@/features/warehouses/warehouse-detail-page"
import { WarehousesPage } from "@/features/warehouses/warehouses-page"
import { AppLayout } from "@/layouts/app-layout"
import { DashboardPage } from "@/routes/dashboard"
import { ForbiddenPage } from "@/routes/forbidden"
import { NotFoundPage } from "@/routes/not-found"
import { RouteErrorPage } from "@/routes/route-error"

/** Ruta protegida por permiso. `internal` además la reserva a usuarios internos. */
function guarded(
  path: string,
  permission: PermissionRequirement,
  element: ReactNode,
  internal = false
): RouteObject {
  const content = <RequirePermission permission={permission}>{element}</RequirePermission>
  return { path, element: internal ? <RequireInternal>{content}</RequireInternal> : content }
}

export const routes: RouteObject[] = [
  {
    path: "/login",
    element: <LoginPage />,
    errorElement: <RouteErrorPage />,
  },
  {
    path: "/",
    element: (
      <ProtectedRoute>
        <AppLayout />
      </ProtectedRoute>
    ),
    errorElement: <RouteErrorPage />,
    children: [
      { index: true, element: <DashboardPage /> },
      {
        path: "usuarios",
        element: (
          <RequirePermission permission="users.read">
            <UsersPage />
          </RequirePermission>
        ),
      },
      {
        path: "clientes",
        element: (
          <RequirePermission permission="customers.read">
            <CustomersPage />
          </RequirePermission>
        ),
      },
      {
        path: "clientes/:customerId",
        element: (
          <RequirePermission permission="customers.read">
            <CustomerDetailPage />
          </RequirePermission>
        ),
      },
      {
        path: "categorias",
        element: (
          <RequirePermission permission="products.read">
            <CategoriesPage />
          </RequirePermission>
        ),
      },
      {
        path: "productos",
        element: (
          <RequirePermission permission="products.read">
            <ProductsPage />
          </RequirePermission>
        ),
      },
      {
        path: "productos/:productId",
        element: (
          <RequirePermission permission="products.read">
            <ProductDetailPage />
          </RequirePermission>
        ),
      },
      {
        path: "identificadores",
        element: (
          <RequirePermission permission="products.read">
            <LookupPage />
          </RequirePermission>
        ),
      },
      {
        path: "lotes",
        element: (
          <RequirePermission permission="products.read">
            <LotsPage />
          </RequirePermission>
        ),
      },
      {
        path: "series",
        element: (
          <RequirePermission permission="products.read">
            <SerialsPage />
          </RequirePermission>
        ),
      },
      guarded("depositos", "warehouses.read", <WarehousesPage />, true),
      guarded("depositos/:warehouseId", "warehouses.read", <WarehouseDetailPage />, true),
      guarded("ubicaciones", "warehouses.read", <LocationsPage />, true),
      guarded("ordenes-recepcion", "receipts.read", <ReceiptOrdersPage />),
      guarded(
        "ordenes-recepcion/nueva",
        ["receipts.create", "warehouses.read"],
        <ReceiptOrderFormPage />,
        true
      ),
      guarded("ordenes-recepcion/:orderId", "receipts.read", <ReceiptOrderDetailPage />),
      guarded(
        "ordenes-recepcion/:orderId/recibir",
        ["receipts.create", "warehouses.read"],
        <RegisterReceiptPage />,
        true
      ),
      guarded("recepciones", "receipts.read", <ReceiptsPage />),
      guarded("recepciones/:receiptId", "receipts.read", <ReceiptDetailPage />),
      guarded("discrepancias", "receipts.read", <DiscrepanciesPage />),
      guarded("inventario", "inventory.read", <InventoryPage />),
      guarded("movimientos", "inventory.read", <MovementsPage />),
      guarded("movimientos/:movementId", "inventory.read", <MovementDetailPage />),
      guarded("transferencias", "inventory.read", <TransfersPage />),
      guarded(
        "transferencias/nueva",
        ["inventory.move", "warehouses.read"],
        <TransferFormPage />,
        true
      ),
      guarded("transferencias/:transferId", "inventory.read", <TransferDetailPage />),
      guarded("reservas", "inventory.read", <ReservationsPage />),
      guarded("reservas/:reservationId", "inventory.read", <ReservationDetailPage />),
      guarded("solicitudes", "requests.read", <RequestsPage />),
      guarded("solicitudes/nueva", "orders.create", <RequestFormPage />),
      guarded("solicitudes/:requestId", "requests.read", <RequestDetailPage />),
      guarded("solicitudes/:requestId/editar", "orders.create", <RequestFormPage />),
      guarded("aprobaciones", "approvals.decide", <ApprovalsPage />, true),
      guarded("aprobaciones/:requestId", "approvals.decide", <ApprovalDecisionPage />, true),
      guarded("politicas-aprobacion", "approvals.manage", <PoliciesPage />, true),
      guarded("pedidos", "orders.read", <OrdersPage />),
      guarded("pedidos/:orderId", "orders.read", <OrderDetailPage />),
      guarded("preparacion", "picking.read", <PickingOrdersPage />, true),
      guarded("preparacion/:pickingId", "picking.read", <PickingDetailPage />, true),
      guarded("diferencias-picking", "picking.read", <PickingDifferencesPage />, true),
      guarded("envios", "shipments.read", <ShipmentsPage />),
      guarded("envios/:shipmentId", "shipments.read", <ShipmentDetailPage />),
      guarded("seguimiento", "shipments.read", <TrackingLookupPage />),
      guarded("seguimiento/:code", "shipments.read", <TrackingLookupPage />),
      guarded("despachos", "shipments.read", <DispatchesPage />, true),
      guarded("despachos/:dispatchId", "shipments.read", <DispatchDetailPage />, true),
      guarded("despachos/:dispatchId/manifiesto", "shipments.read", <DispatchManifestPage />, true),
      guarded("entregas", "deliveries.read", <DeliveriesPage />),
      guarded("entregas/:shipmentId", "deliveries.read", <DeliveryDetailPage />),
      guarded("incidencias", "incidents.read", <IncidentsPage />),
      guarded("incidencias/nueva", "incidents.create", <NewIncidentPage />),
      guarded("incidencias/tipos", "incidents.configure", <IncidentTypesPage />, true),
      guarded("incidencias/:incidentId", "incidents.read", <IncidentDetailPage />),
      guarded("transportistas", "carriers.read", <CarriersPage />, true),
      guarded("transportistas/:carrierId", "carriers.read", <CarrierDetailPage />, true),
      guarded("auditoria", "audit.read", <AuditPage />, true),
      guarded("reportes", "reports.read", <ReportCatalogPage />),
      guarded("reportes/:code", "reports.read", <ReportViewerPage />),
      guarded("indicadores", "reports.read", <IndicatorsPage />),
      guarded("portal", "reports.read", <PortalPage />),
      guarded("trazabilidad", "traceability.read", <TraceabilityPage />),
      guarded("trazabilidad/productos/:id", "traceability.read", <ProductTrajectoryPage />),
      guarded("trazabilidad/lotes/:id", "traceability.read", <LotTrajectoryPage />),
      guarded("trazabilidad/series/:id", "traceability.read", <SerialTrajectoryPage />),
      guarded("trazabilidad/:kind/:id", "traceability.read", <TimelinePage />),
      guarded("notificaciones", "notifications.read", <NotificationsPage />),
      guarded("notificaciones/preferencias", "notifications.read", <NotificationPreferencesPage />),
      guarded("integraciones", "integrations.manage", <IntegrationsPage />, true),
      guarded("roles", "roles.read", <RolesPage />),
      { path: "403", element: <ForbiddenPage /> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]

export function createAppRouter() {
  return createBrowserRouter(routes)
}
