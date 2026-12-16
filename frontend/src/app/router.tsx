import { createBrowserRouter, type RouteObject } from "react-router"

import { AppLayout } from "@/layouts/app-layout"
import { DashboardPage } from "@/routes/dashboard"
import { NotFoundPage } from "@/routes/not-found"
import { RouteErrorPage } from "@/routes/route-error"

export const routes: RouteObject[] = [
  {
    path: "/",
    element: <AppLayout />,
    errorElement: <RouteErrorPage />,
    children: [
      { index: true, element: <DashboardPage /> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]

export function createAppRouter() {
  return createBrowserRouter(routes)
}
