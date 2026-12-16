import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { getAccessToken } from "@/services/session"
import {
  apiError,
  clearCsrfCookie,
  CSRF_VALUE,
  mockApi,
  page,
  setCsrfCookie,
} from "@/test/fetch-mock"
import { authResponse, renderRoute } from "@/test/render"

const andinaUser = {
  id: "00000000-0000-4000-8000-0000000000a1",
  email: "cliente.andina@trace.local",
  first_name: "Carla",
  last_name: "Andina",
  full_name: "Carla Andina",
  user_type: "external" as const,
  customer: {
    id: "00000000-0000-4000-8000-00000000c001",
    business_name: "Distribuidora Andina S.A.",
  },
  roles: [{ id: 10, name: "CUSTOMER_USER", customer_id: "00000000-0000-4000-8000-00000000c001" }],
  permissions: [
    "customers.read",
    "inventory.read",
    "orders.create",
    "orders.read",
    "products.read",
    "reports.read",
    "requests.read",
    "shipments.read",
  ] as const,
}

function external() {
  return authResponse({ ...andinaUser, permissions: [...andinaUser.permissions] })
}

async function openUserMenu(name = "Ana Admin") {
  const user = userEvent.setup()
  await user.click(await screen.findByRole("button", { name: `Menú de usuario: ${name}` }))
  return user
}

describe("Sesión: rutas protegidas, permisos, cierre y restauración", () => {
  afterEach(() => {
    vi.restoreAllMocks()
    clearCsrfCookie()
  })

  // ------------------------------------------------------------------ ruta protegida
  it("sin sesión redirige a /login guardando la ruta original", async () => {
    const api = mockApi()

    const { router } = renderRoute("/clientes?q=and", { session: null })

    await waitFor(() => expect(router.state.location.pathname).toBe("/login"))
    expect(router.state.location.state).toEqual({ from: "/clientes?q=and" })
    expect(screen.getByRole("heading", { name: "Iniciar sesión" })).toBeInTheDocument()
    // Sin cookie CSRF no hay sesión que restaurar: no se llama a /auth/refresh.
    expect(api.calls("POST /auth/refresh")).toHaveLength(0)
    expect(api.calls("GET /customers")).toHaveLength(0)
  })

  // ------------------------------------------------------------------ permisos
  it("una ruta sin permiso muestra 403 (cliente externo en /usuarios)", async () => {
    const api = mockApi()

    const { router } = renderRoute("/usuarios", { session: external() })

    expect(await screen.findByRole("heading", { name: "Sin permisos" })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe("/403")
    expect(api.calls("GET /users")).toHaveLength(0)
  })

  it("con el permiso la ruta se muestra y llama a la API con Bearer", async () => {
    const api = mockApi({
      "GET /customers": page([
        {
          id: andinaUser.customer.id,
          business_name: "Distribuidora Andina S.A.",
          tax_identifier: "30-71000001-1",
          email: null,
          phone: null,
          address: null,
          is_active: true,
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
        },
      ]),
    })

    renderRoute("/clientes", { session: external() })

    expect(await screen.findByRole("heading", { name: "Clientes" })).toBeInTheDocument()
    expect(
      await screen.findByText("Distribuidora Andina S.A.", { selector: "td *, td" })
    ).toBeInTheDocument()
    const [request] = api.calls("GET /customers")
    expect(request.headers.get("Authorization")).toBe("Bearer test-access-token")
  })

  it("la navegación lateral solo muestra los módulos permitidos", async () => {
    mockApi()
    renderRoute("/", { session: external() })

    const nav = (await screen.findAllByRole("navigation", { name: "Navegación principal" }))[0]
    expect(within(nav).getByRole("link", { name: /Clientes/ })).toHaveAttribute("href", "/clientes")
    expect(within(nav).queryByRole("link", { name: /Usuarios/ })).not.toBeInTheDocument()
    expect(within(nav).queryByText("Roles y permisos")).not.toBeInTheDocument()
    expect(within(nav).queryByText("Auditoría")).not.toBeInTheDocument()
    expect(within(nav).queryByText("Recepciones")).not.toBeInTheDocument()
    expect(within(nav).getByRole("link", { name: /Pedidos/ })).toHaveAttribute("href", "/pedidos")
    expect(within(nav).getByRole("link", { name: /Solicitudes/ })).toHaveAttribute(
      "href",
      "/solicitudes"
    )
    expect(within(nav).queryByText("Preparación")).not.toBeInTheDocument()
    expect(within(nav).queryByText("Aprobaciones")).not.toBeInTheDocument()
    expect(await screen.findByText("Operativa")).toBeInTheDocument()
  })

  it("un administrador ve Usuarios y Clientes en la navegación", async () => {
    mockApi()
    renderRoute("/")

    const nav = (await screen.findAllByRole("navigation", { name: "Navegación principal" }))[0]
    expect(within(nav).getByRole("link", { name: /Usuarios/ })).toHaveAttribute("href", "/usuarios")
    expect(within(nav).getByRole("link", { name: /Clientes/ })).toHaveAttribute("href", "/clientes")
    expect(within(nav).getByText("Auditoría")).toBeInTheDocument()
    expect(await screen.findByText("Operativa")).toBeInTheDocument()
  })

  it("el menú de usuario muestra el cliente del usuario externo", async () => {
    mockApi()
    renderRoute("/", { session: external() })

    expect(
      await screen.findByRole("button", { name: "Menú de usuario: Carla Andina" })
    ).toHaveTextContent("Distribuidora Andina S.A.")
    expect(await screen.findByText("Operativa")).toBeInTheDocument()
  })

  // ------------------------------------------------------------------ logout
  it("cerrar sesión llama a /auth/logout con CSRF, borra el token y vuelve a /login", async () => {
    setCsrfCookie()
    const api = mockApi({ "POST /auth/logout": () => new Response(null, { status: 204 }) })
    const { router } = renderRoute("/clientes")
    await screen.findByRole("heading", { name: "Clientes" })

    const user = await openUserMenu()
    await user.click(await screen.findByRole("menuitem", { name: "Cerrar sesión" }))

    await waitFor(() => expect(router.state.location.pathname).toBe("/login"))
    const [logout] = api.calls("POST /auth/logout")
    expect(logout.headers.get("X-CSRF-TOKEN")).toBe(CSRF_VALUE)
    expect(logout.credentials).toBe("include")
    expect(getAccessToken()).toBeNull()
    // Cierre explícito: no se guarda la ruta anterior para volver.
    expect(router.state.location.state).toBeNull()
    expect(screen.queryByText("Tu sesión finalizó")).not.toBeInTheDocument()
  })

  it("cierra la sesión local aunque /auth/logout falle por red", async () => {
    setCsrfCookie()
    mockApi({
      "POST /auth/logout": () => Promise.reject(new TypeError("Failed to fetch")),
    })
    const { router } = renderRoute("/")

    const user = await openUserMenu()
    await user.click(await screen.findByRole("menuitem", { name: "Cerrar sesión" }))

    await waitFor(() => expect(router.state.location.pathname).toBe("/login"))
    expect(getAccessToken()).toBeNull()
  })

  // ------------------------------------------------------------------ restauración
  it("al cargar restaura la sesión con /auth/refresh (cookie) mostrando una pantalla de carga", async () => {
    setCsrfCookie()
    let resolveRefresh: (r: Response) => void = () => {}
    const api = mockApi({
      "POST /auth/refresh": () =>
        new Promise<Response>((resolve) => {
          resolveRefresh = resolve
        }),
      "GET /users": page([]),
    })

    const { router } = renderRoute("/usuarios", { session: null })

    expect(screen.getByRole("status", { name: "Restaurando sesión" })).toBeInTheDocument()
    await waitFor(() => expect(api.calls("POST /auth/refresh")).toHaveLength(1))
    resolveRefresh(
      new Response(JSON.stringify(authResponse({}, "token-restaurado")), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    )

    expect(await screen.findByRole("heading", { name: "Usuarios" })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe("/usuarios")
    const [refresh] = api.calls("POST /auth/refresh")
    expect(refresh.headers.get("X-CSRF-TOKEN")).toBe(CSRF_VALUE)
    expect(refresh.credentials).toBe("include")
    expect(getAccessToken()).toBe("token-restaurado")
    await waitFor(() =>
      expect(api.calls("GET /users")[0]?.headers.get("Authorization")).toBe(
        "Bearer token-restaurado"
      )
    )
  })

  it("si la restauración falla queda anónimo y va a /login", async () => {
    setCsrfCookie()
    mockApi({
      "POST /auth/refresh": () =>
        apiError(401, "invalid_refresh_token", "x", { reason: "session_revoked" }),
    })

    const { router } = renderRoute("/", { session: null })

    await waitFor(() => expect(router.state.location.pathname).toBe("/login"))
    expect(router.state.location.state).toEqual({ from: "/" })
    expect(getAccessToken()).toBeNull()
  })

  // ------------------------------------------------------------------ vencimiento en uso
  it("si el token vence y el refresh falla, vuelve a /login avisando que la sesión finalizó", async () => {
    setCsrfCookie()
    mockApi({
      "GET /customers": () => apiError(401, "token_expired", "vencido"),
      "POST /auth/refresh": () =>
        apiError(401, "invalid_refresh_token", "x", { reason: "expired" }),
    })

    const { router } = renderRoute("/clientes")

    await waitFor(() => expect(router.state.location.pathname).toBe("/login"))
    expect(router.state.location.state).toEqual({ from: "/clientes" })
    expect(await screen.findByText("Tu sesión finalizó")).toBeInTheDocument()
  })

  it("si el token vence pero el refresh funciona, la página carga sin interrumpir al usuario", async () => {
    setCsrfCookie()
    const api = mockApi({
      "GET /users": (request) =>
        request.headers.get("Authorization") === "Bearer token-renovado"
          ? new Response(JSON.stringify(page([])), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            })
          : apiError(401, "token_expired", "vencido"),
      "POST /auth/refresh": () =>
        new Response(JSON.stringify(authResponse({}, "token-renovado")), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
    })

    const { router } = renderRoute("/usuarios")

    expect(await screen.findByText("Todavía no hay usuarios registrados.")).toBeInTheDocument()
    expect(router.state.location.pathname).toBe("/usuarios")
    expect(api.calls("POST /auth/refresh")).toHaveLength(1)
  })
})
