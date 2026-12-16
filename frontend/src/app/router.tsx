import { createBrowserRouter, type RouteObject } from "react-router"

import { RequirePermission } from "@/features/auth/can"
import { LoginPage } from "@/features/auth/login-page"
import { ProtectedRoute } from "@/features/auth/protected-route"
import { CategoriesPage } from "@/features/categories/categories-page"
import { CustomerDetailPage } from "@/features/customers/customer-detail-page"
import { CustomersPage } from "@/features/customers/customers-page"
import { LookupPage } from "@/features/identifiers/lookup-page"
import { LotsPage } from "@/features/lots/lots-page"
import { ProductDetailPage } from "@/features/products/product-detail-page"
import { ProductsPage } from "@/features/products/products-page"
import { SerialsPage } from "@/features/serials/serials-page"
import { UsersPage } from "@/features/users/users-page"
import { AppLayout } from "@/layouts/app-layout"
import { DashboardPage } from "@/routes/dashboard"
import { ForbiddenPage } from "@/routes/forbidden"
import { NotFoundPage } from "@/routes/not-found"
import { RouteErrorPage } from "@/routes/route-error"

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
      { path: "403", element: <ForbiddenPage /> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]

export function createAppRouter() {
  return createBrowserRouter(routes)
}
