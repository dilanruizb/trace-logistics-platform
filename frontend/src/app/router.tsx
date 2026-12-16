import type { ReactNode } from "react"
import { createBrowserRouter, type RouteObject } from "react-router"

import { RequireInternal, RequirePermission } from "@/features/auth/can"
import { LoginPage } from "@/features/auth/login-page"
import type { PermissionRequirement } from "@/features/auth/permissions"
import { ProtectedRoute } from "@/features/auth/protected-route"
import { CategoriesPage } from "@/features/categories/categories-page"
import { CustomerDetailPage } from "@/features/customers/customer-detail-page"
import { CustomersPage } from "@/features/customers/customers-page"
import { DiscrepanciesPage } from "@/features/discrepancies/discrepancies-page"
import { LookupPage } from "@/features/identifiers/lookup-page"
import { InventoryPage } from "@/features/inventory/inventory-page"
import { LocationsPage } from "@/features/locations/locations-page"
import { LotsPage } from "@/features/lots/lots-page"
import { MovementDetailPage } from "@/features/movements/movement-detail-page"
import { MovementsPage } from "@/features/movements/movements-page"
import { ProductDetailPage } from "@/features/products/product-detail-page"
import { ProductsPage } from "@/features/products/products-page"
import { ReceiptOrderDetailPage } from "@/features/receipt-orders/receipt-order-detail-page"
import { ReceiptOrderFormPage } from "@/features/receipt-orders/receipt-order-form-page"
import { ReceiptOrdersPage } from "@/features/receipt-orders/receipt-orders-page"
import { ReceiptDetailPage } from "@/features/receipts/receipt-detail-page"
import { ReceiptsPage } from "@/features/receipts/receipts-page"
import { RegisterReceiptPage } from "@/features/receipts/register-receipt-page"
import { ReservationDetailPage } from "@/features/reservations/reservation-detail-page"
import { ReservationsPage } from "@/features/reservations/reservations-page"
import { SerialsPage } from "@/features/serials/serials-page"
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
      { path: "403", element: <ForbiddenPage /> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]

export function createAppRouter() {
  return createBrowserRouter(routes)
}
