import { expect, test, type APIRequestContext } from "@playwright/test"

import { ADMIN, ANDINA, DEMO_PASSWORD, login } from "./support/session"

// Etapa 3: catálogo de extremo a extremo contra la API real (requiere `flask seed demo`).
// Cada corrida usa SKU y códigos únicos porque la base de la pila persiste entre corridas.

async function apiToken(request: APIRequestContext, email: string): Promise<string> {
  const response = await request.post("/api/v1/auth/login", {
    data: { email, password: DEMO_PASSWORD },
  })
  expect(response.ok()).toBeTruthy()
  return (await response.json()).access_token as string
}

test.describe("Catálogo", () => {
  test("alta de producto, SKU duplicado, QR, lote y búsqueda por código", async ({ page }) => {
    const suffix = `${Date.now()}`.slice(-8)
    const sku = `E2E-${suffix}`
    const lotCode = `LOT-${suffix}`

    await login(page, ADMIN)
    await page.goto("/productos")
    await page.getByRole("button", { name: "Nuevo producto" }).click()
    let dialog = page.getByRole("dialog")
    await dialog.getByLabel("Cliente propietario").selectOption({ label: ANDINA.customer })
    await dialog.getByLabel("SKU").fill(sku)
    await dialog.getByLabel("Nombre").fill(`Producto e2e ${suffix}`)
    await dialog.getByLabel("Unidad de medida").selectOption("UNIT")
    await dialog.getByLabel("Seguimiento").selectOption("LOT")
    await dialog.getByRole("button", { name: "Crear producto" }).click()
    await expect(dialog).toBeHidden()
    // El alta lleva al detalle del producto creado.
    await expect(page.getByRole("heading", { name: `Producto e2e ${suffix}` })).toBeVisible()
    const detailUrl = page.url()

    // El mismo SKU (en minúsculas) para el mismo cliente lo rechaza el backend.
    await page.goto("/productos")
    await page.getByRole("button", { name: "Nuevo producto" }).click()
    dialog = page.getByRole("dialog")
    await dialog.getByLabel("Cliente propietario").selectOption({ label: ANDINA.customer })
    await dialog.getByLabel("SKU").fill(sku.toLowerCase())
    await dialog.getByLabel("Nombre").fill("Duplicado")
    await dialog.getByLabel("Unidad de medida").selectOption("UNIT")
    await dialog.getByRole("button", { name: "Crear producto" }).click()
    await expect(dialog.getByText("Ya existe un producto con ese SKU para el cliente.")).toBeVisible()
    await dialog.getByRole("button", { name: "Cancelar" }).click()

    await expect(dialog).toBeHidden()
    await page.goto(detailUrl)
    await expect(page.getByRole("heading", { name: `Producto e2e ${suffix}` })).toBeVisible()

    // QR generado por TRACE: valor opaco, sin el SKU ni el cliente.
    await page.getByRole("button", { name: "Nuevo identificador" }).click()
    dialog = page.getByRole("dialog")
    await dialog.getByLabel("Tipo").selectOption("QR")
    await dialog.getByRole("button", { name: "Agregar identificador" }).click()
    await expect(dialog).toBeHidden()
    const qrValue = page.getByText(/^TRC-[A-Z0-9]{16}$/).first()
    await expect(qrValue).toBeVisible()
    expect(await qrValue.innerText()).not.toContain(sku)

    // Lote desde el detalle del producto.
    await page.getByRole("tab", { name: /Lotes/ }).click()
    await page.getByRole("button", { name: "Nuevo lote" }).click()
    dialog = page.getByRole("dialog")
    await dialog.getByLabel("Código de lote").fill(lotCode)
    await dialog.getByRole("button", { name: "Crear lote" }).click()
    await expect(dialog).toBeHidden()
    await expect(page.getByText(lotCode)).toBeVisible()

    // Lector de códigos: tipea el código y envía Enter.
    await page.goto("/identificadores")
    const scanner = page.getByPlaceholder("Escaneá un código y presioná Enter…")
    await expect(scanner).toBeFocused()
    await scanner.pressSequentially(lotCode.toLowerCase())
    await scanner.press("Enter")
    const matches = page.getByRole("table", { name: "Coincidencias" })
    await expect(matches.getByText(`Producto e2e ${suffix}`)).toBeVisible()
    await expect(scanner).toHaveValue("")
  })

  test("aislamiento A/B: cliente Andina no ve productos de Plata", async ({ page, request }) => {
    const adminToken = await apiToken(request, ADMIN.email)
    const plata = await request.get("/api/v1/products?q=PLA-ROUTER-AX", {
      headers: { Authorization: `Bearer ${adminToken}` },
    })
    const plataProduct = (await plata.json()).items[0]
    expect(plataProduct.sku).toBe("PLA-ROUTER-AX")

    await login(page, ANDINA)
    await page.goto("/productos")
    await expect(page.getByText("Agua mineral 500 ml")).toBeVisible()
    await expect(page.getByText("Router Wi-Fi AX3000")).toHaveCount(0)
    await expect(page.getByRole("button", { name: "Nuevo producto" })).toHaveCount(0)

    const andinaToken = await apiToken(request, ANDINA.email)
    const direct = await request.get(`/api/v1/products/${plataProduct.id}`, {
      headers: { Authorization: `Bearer ${andinaToken}` },
    })
    expect(direct.status()).toBe(404)
    const lookup = await request.get("/api/v1/identifiers/lookup?code=PN-AX3000-0001", {
      headers: { Authorization: `Bearer ${andinaToken}` },
    })
    expect((await lookup.json()).matches).toEqual([])
  })
})
