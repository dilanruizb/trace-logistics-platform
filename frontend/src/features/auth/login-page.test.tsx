import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { getAccessToken } from "@/services/session"
import { apiError, clearCsrfCookie, mockApi, page } from "@/test/fetch-mock"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"

async function fillAndSubmit(email = "admin@trace.local", password = "Trace-Demo-2026!") {
  const user = userEvent.setup()
  const emailInput = await screen.findByLabelText("Email")
  await user.clear(emailInput)
  if (email) await user.type(emailInput, email)
  if (password) await user.type(screen.getByLabelText("Contraseña"), password)
  await user.click(screen.getByRole("button", { name: "Ingresar" }))
  return user
}

describe("LoginPage", () => {
  afterEach(() => {
    vi.restoreAllMocks()
    clearCsrfCookie()
  })

  it("inicia sesión, guarda el token solo en memoria y redirige al panel", async () => {
    const api = mockApi({ "POST /auth/login": authResponse({}, "token-login") })

    renderRoute("/login", { session: null })
    await fillAndSubmit("Admin@Trace.Local ", "Trace-Demo-2026!")

    expect(await screen.findByRole("heading", { name: "Panel" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Menú de usuario: Ana Admin" })).toBeInTheDocument()
    const [login] = api.calls("POST /auth/login")
    // El email se envía recortado (el backend rechaza espacios y normaliza mayúsculas).
    expect(login.body).toEqual({ email: "Admin@Trace.Local", password: "Trace-Demo-2026!" })
    expect(login.credentials).toBe("include")
    expect(login.headers.get("Authorization")).toBeNull()
    expect(getAccessToken()).toBe("token-login")
    expect(JSON.stringify({ ...localStorage })).not.toContain("token-login")
    expect(JSON.stringify({ ...sessionStorage })).not.toContain("token-login")
    expect(document.cookie).not.toContain("token-login")
  })

  it("vuelve a la ruta protegida original después del login", async () => {
    mockApi({
      "POST /auth/login": authResponse(),
      "GET /users": page([]),
    })

    const { router } = renderRoute("/usuarios", { session: null })
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"))
    expect(router.state.location.state).toEqual({ from: "/usuarios" })
    await fillAndSubmit()

    expect(await screen.findByRole("heading", { name: "Usuarios" })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe("/usuarios")
  })

  it("ignora un destino externo en state.from (sin redirección abierta)", async () => {
    mockApi({ "POST /auth/login": authResponse() })

    const { router } = renderRoute("/login", { session: null, state: { from: "//evil.test/x" } })
    await fillAndSubmit()

    await waitFor(() => expect(router.state.location.pathname).toBe("/"))
  })

  it("valida los campos antes de llamar a la API", async () => {
    const api = mockApi()
    renderRoute("/login", { session: null })

    await fillAndSubmit("", "")
    expect(await screen.findByText("Ingresá tu email.")).toBeInTheDocument()
    expect(screen.getByText("Ingresá tu contraseña.")).toBeInTheDocument()

    await fillAndSubmit("no-es-un-email", "x")
    expect(await screen.findByText("Ingresá un email válido.")).toBeInTheDocument()
    expect(api.calls("POST /auth/login")).toHaveLength(0)
  })

  it("muestra credenciales incorrectas (invalid_credentials) y limpia la contraseña", async () => {
    mockApi({
      "POST /auth/login": () =>
        apiError(401, "invalid_credentials", "Email o contraseña incorrectos."),
    })
    const { router } = renderRoute("/login", { session: null })

    await fillAndSubmit("admin@trace.local", "mala-clave")

    const alert = await screen.findByRole("alert")
    expect(within(alert).getByText("Credenciales incorrectas")).toBeInTheDocument()
    expect(screen.getByLabelText("Contraseña")).toHaveValue("")
    expect(router.state.location.pathname).toBe("/login")
    expect(getAccessToken()).toBeNull()
  })

  it("muestra el bloqueo temporal (429 too_many_attempts) con el tiempo de Retry-After", async () => {
    mockApi({
      "POST /auth/login": () =>
        jsonResponse({ error: { code: "too_many_attempts", message: "x", details: {} } }, 429, {
          "Retry-After": "120",
        }),
    })
    renderRoute("/login", { session: null })

    await fillAndSubmit()

    const alert = await screen.findByRole("alert")
    expect(within(alert).getByText("Demasiados intentos")).toBeInTheDocument()
    expect(within(alert).getByText(/Esperá 2 minutos/)).toBeInTheDocument()
  })

  it("muestra un error de red cuando el servidor no responde", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"))
    renderRoute("/login", { session: null })

    await fillAndSubmit()

    const alert = await screen.findByRole("alert")
    expect(within(alert).getByText("Sin conexión con el servidor")).toBeInTheDocument()
  })

  it("muestra servicio no disponible ante un 500", async () => {
    mockApi({ "POST /auth/login": () => apiError(500, "internal_server_error", "Error") })
    renderRoute("/login", { session: null })

    await fillAndSubmit()

    expect(await screen.findByText("Servicio no disponible")).toBeInTheDocument()
  })

  it("muestra los errores de validación del backend por campo (422)", async () => {
    mockApi({
      "POST /auth/login": () =>
        apiError(422, "validation_error", "Datos inválidos", { email: ["Email inválido."] }),
    })
    renderRoute("/login", { session: null })

    await fillAndSubmit()

    expect(await screen.findByText("Email inválido.")).toBeInTheDocument()
  })

  it("deshabilita el formulario mientras envía", async () => {
    mockApi({ "POST /auth/login": () => new Promise<Response>(() => {}) })
    renderRoute("/login", { session: null })

    await fillAndSubmit()

    expect(await screen.findByRole("button", { name: "Ingresando…" })).toBeDisabled()
    expect(screen.getByLabelText("Email")).toBeDisabled()
  })

  it("un usuario ya autenticado que entra a /login va al panel", async () => {
    mockApi()
    const { router } = renderRoute("/login")

    await waitFor(() => expect(router.state.location.pathname).toBe("/"))
  })
})
