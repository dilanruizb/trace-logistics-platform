import { createBrowserRouter, type RouteObject } from "react-router"

import { CustomersPage } from "@/features/customers/customers-page"
import { RequirePermission } from "@/features/auth/can"
import { LoginPage } from "@/features/auth/login-page"
import { ProtectedRoute } from "@/features/auth/protected-route"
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
      { path: "403", element: <ForbiddenPage /> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]

export function createAppRouter() {
  return createBrowserRouter(routes)
}
