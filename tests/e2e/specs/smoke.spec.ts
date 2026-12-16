import { expect, test } from "@playwright/test"

test.describe("Infraestructura inicial", () => {
  test("la API responde el estado de salud a través del frontend", async ({ request }) => {
    const response = await request.get("/api/v1/health")
    expect(response.status()).toBe(200)
    expect(await response.json()).toMatchObject({
      status: "ok",
      services: { postgres: "up", mongodb: "up" },
    })
  })

  test("el panel muestra el estado real del sistema", async ({ page }) => {
    await page.goto("/")
    await expect(page.getByRole("heading", { level: 1, name: "Panel" })).toBeVisible()
    const services = page.getByRole("list", { name: "Componentes del sistema" })
    await expect(services).toBeVisible()
    await expect(services.getByText("Operativa")).toBeVisible()
    await expect(services.getByText("Operativo")).toHaveCount(2)
  })

  test("una ruta inexistente muestra la página 404", async ({ page }) => {
    await page.goto("/ruta-que-no-existe")
    await expect(page.getByText(/404|no encontrada|no existe/i).first()).toBeVisible()
  })
})
