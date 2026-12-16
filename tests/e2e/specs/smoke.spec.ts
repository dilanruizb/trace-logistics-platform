import { expect, test } from "@playwright/test"

import { ADMIN, login } from "./support/session"

test.describe("Infraestructura inicial", () => {
  test("la API responde el estado de salud a través del frontend", async ({ request }) => {
    const response = await request.get("/api/v1/health")
    expect(response.status()).toBe(200)
    expect(await response.json()).toMatchObject({
      status: "ok",
      services: { postgres: "up", mongodb: "up" },
    })
  })

  test("el panel (tras iniciar sesión) muestra el estado real del sistema", async ({ page }) => {
    await login(page, ADMIN)
    await expect(page.getByRole("heading", { level: 1, name: "Panel" })).toBeVisible()
    const services = page.getByRole("list", { name: "Componentes del sistema" })
    await expect(services).toBeVisible()
    await expect(services.getByText("Operativa")).toBeVisible()
    await expect(services.getByText("Operativo")).toHaveCount(2)
  })

  test("una ruta inexistente muestra la página 404", async ({ page }) => {
    await login(page, ADMIN)
    await page.goto("/ruta-que-no-existe")
    await expect(page.getByText(/404|no encontrada|no existe/i).first()).toBeVisible()
  })

  test("sin sesión el panel redirige a /login", async ({ page }) => {
    await page.goto("/")
    await expect(page).toHaveURL(/\/login$/)
    await expect(page.getByRole("heading", { name: "Iniciar sesión" })).toBeVisible()
  })
})
