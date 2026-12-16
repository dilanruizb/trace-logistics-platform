import { QueryClient } from "@tanstack/react-query"
import { render } from "@testing-library/react"
import { createMemoryRouter, RouterProvider } from "react-router"

import { AppProviders } from "@/app/providers"
import { routes } from "@/app/router"
import type { HealthResponse } from "@/types/api"

/** Renderiza la app completa (layout + rutas) en memoria, sin reintentos de TanStack Query. */
export function renderRoute(path: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  })
  const router = createMemoryRouter(routes, { initialEntries: [path] })

  return {
    router,
    queryClient,
    ...render(
      <AppProviders queryClient={queryClient}>
        <RouterProvider router={router} />
      </AppProviders>
    ),
  }
}

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  })
}

export const healthyResponse: HealthResponse = {
  status: "ok",
  version: "0.1.0",
  services: { postgres: "up", mongodb: "up" },
}

export const degradedResponse: HealthResponse = {
  status: "degraded",
  version: "0.1.0",
  services: { postgres: "up", mongodb: "down" },
}
