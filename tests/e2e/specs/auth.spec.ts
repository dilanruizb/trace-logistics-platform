import { expect, test } from "@playwright/test"

import { ADMIN, ANDINA, PLATA_CUSTOMER, login, logout, submitLogin } from "./support/session"

// Ojo: el backend limita los logins fallidos (5 por email / 20 por IP en 15 minutos) y todas las
// pruebas salen de la misma IP. Solo una prueba usa credenciales inválidas, con un email inexistente.

test.describe("Autenticación", () => {
  test("login real con el administrador lleva al panel", async ({ page }) => {
    await login(page, ADMIN)

    await expect(page).toHaveURL(/\/$/)
    await expect(page.getByRole("heading", { level: 1, name: "Panel" })).toBeVisible()
    // El access token no se persiste en el navegador.
    const storage = await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }))
    expect(storage).not.toMatch(/eyJ/)
    const cookies = await page.context().cookies()
    const refresh = cookies.find((c) => c.name === "trace_refresh_token")
    expect(refresh?.httpOnly).toBe(true)
    expect(refresh?.sameSite).toBe("Strict")
    expect(refresh?.path).toBe("/api/v1/auth")
    expect(cookies.find((c) => c.name === "trace_csrf_refresh")?.httpOnly).toBe(false)
  })

  test("credenciales inválidas muestran un error y no inician sesión", async ({ page }, testInfo) => {
    // Email único por ejecución: no acumula fallos en el límite por email entre corridas.
    const email = `e2e-no-existe-${testInfo.project.name}-${Date.now()}@trace.local`
    await page.goto("/login")
    await submitLogin(page, email, "Clave-incorrecta-1")

    await expect(page.getByRole("alert")).toContainText("Credenciales incorrectas")
    await expect(page).toHaveURL(/\/login$/)
    await expect(page.getByLabel("Contraseña", { exact: true })).toHaveValue("")
  })

  test("una ruta protegida sin sesión redirige a /login y vuelve tras ingresar", async ({ page }) => {
    await page.goto("/clientes")
    await expect(page).toHaveURL(/\/login$/)
    await expect(page.getByRole("heading", { name: "Iniciar sesión" })).toBeVisible()

    await submitLogin(page, ADMIN.email)

    await expect(page).toHaveURL(/\/clientes$/)
    await expect(page.getByRole("heading", { level: 1, name: "Clientes" })).toBeVisible()
  })

  test("recargar la página mantiene la sesión (refresh por cookie)", async ({ page }) => {
    await login(page, ADMIN)
    await page.goto("/usuarios")
    await expect(page.getByRole("heading", { level: 1, name: "Usuarios" })).toBeVisible()

    const refreshed = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/auth/refresh") && r.request().method() === "POST"
    )
    await page.reload()
    expect((await refreshed).status()).toBe(200)

    await expect(page).toHaveURL(/\/usuarios$/)
    await expect(page.getByRole("heading", { level: 1, name: "Usuarios" })).toBeVisible()
    await expect(page.getByRole("button", { name: `Menú de usuario: ${ADMIN.name}` })).toBeVisible()
    await expect(page.getByRole("table", { name: "Usuarios" })).toContainText(ANDINA.email)
  })

  test("cerrar sesión vuelve a /login y la sesión no se restaura al recargar", async ({ page }) => {
    await login(page, ADMIN)

    await logout(page, ADMIN)

    await page.goto("/usuarios")
    await expect(page).toHaveURL(/\/login$/)
    await page.reload()
    await expect(page).toHaveURL(/\/login$/)
    await expect(page.getByRole("heading", { name: "Iniciar sesión" })).toBeVisible()
  })
})

test.describe("Aislamiento por cliente", () => {
  test("cliente.andina no accede a /usuarios y solo ve su cliente", async ({ page }) => {
    await login(page, ANDINA)

    // La navegación no ofrece Usuarios (ni en el menú lateral ni en el móvil).
    await expect(page.getByRole("link", { name: /Usuarios/ })).toHaveCount(0)

    await page.goto("/usuarios")
    await expect(page).toHaveURL(/\/403$/)
    await expect(page.getByRole("heading", { name: "Sin permisos" })).toBeVisible()

    await page.goto("/clientes")
    const table = page.getByRole("table", { name: "Clientes" })
    await expect(table).toContainText(ANDINA.customer)
    await expect(table).not.toContainText(PLATA_CUSTOMER)
    await expect(table.locator("tbody tr")).toHaveCount(1)
  })

  test("la API rechaza a cliente.andina en /users aunque saltee la UI", async ({ page }) => {
    await login(page, ANDINA)
    const result = await page.evaluate(async () => {
      const csrf = document.cookie
        .split("; ")
        .find((c) => c.startsWith("trace_csrf_refresh="))
        ?.split("=")[1]
      const r = await fetch("/api/v1/auth/refresh", {
        method: "POST",
        credentials: "include",
        headers: { "X-CSRF-TOKEN": decodeURIComponent(csrf ?? "") },
      })
      const body = await r.json()
      const users = await fetch("/api/v1/users", {
        headers: { Authorization: `Bearer ${body.access_token}` },
      })
      return { status: users.status, body: await users.json() }
    })

    expect(result.status).toBe(403)
    expect(result.body.error.code).toBe("forbidden")
  })
})
