import {
  expect,
  test,
  type APIRequestContext,
  type Locator,
  type Page,
} from "@playwright/test";

import { ADMIN, ANDINA, DEMO_PASSWORD, login } from "./support/session";

// Etapa 4: depósitos, recepción, discrepancias e inventario contra la API real.
// Requiere `flask seed demo` (clientes, usuarios y depósitos DEP-CENTRAL / DEP-NORTE).
// La base de la pila persiste entre corridas: cada corrida usa un producto con SKU único.

const API = "/api/v1";

async function apiToken(
  request: APIRequestContext,
  email: string,
): Promise<string> {
  const response = await request.post(`${API}/auth/login`, {
    data: { email, password: DEMO_PASSWORD },
  });
  expect(response.ok()).toBeTruthy();
  return (await response.json()).access_token as string;
}

async function apiGet<T>(
  request: APIRequestContext,
  token: string,
  path: string,
): Promise<T> {
  const response = await request.get(`${API}${path}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  expect(response.ok(), `${path} -> ${response.status()}`).toBeTruthy();
  return (await response.json()) as T;
}

interface Page_<T> {
  items: T[];
}

/** Texto de la celda visible de `row` bajo el encabezado `header` (las columnas ocultas por
 * tamaño de pantalla no cuentan, igual que en la tabla renderizada). */
async function cellUnder(
  table: Locator,
  row: Locator,
  header: string,
): Promise<string> {
  const headers = await table.getByRole("columnheader").allInnerTexts();
  const index = headers.findIndex((text) => text.trim() === header);
  expect(
    index,
    `columna ${header} en ${headers.join(" | ")}`,
  ).toBeGreaterThanOrEqual(0);
  return (await row.getByRole("cell").nth(index).innerText()).trim();
}

async function openNavigation(page: Page): Promise<Locator> {
  const toggle = page.getByRole("button", { name: "Abrir menú" });
  if (await toggle.isVisible()) await toggle.click();
  const nav = page
    .getByRole("navigation", { name: "Navegación principal" })
    .last();
  await expect(nav).toBeVisible();
  return nav;
}

test.describe("Inventario", () => {
  test("orden, recepción parcial con dañados, discrepancia resuelta, inventario y movimientos", async ({
    page,
    request,
  }) => {
    const suffix =
      `${Date.now()}`.slice(-8) +
      test.info().project.name.slice(0, 1).toUpperCase();
    const sku = `E2E-INV-${suffix}`;
    const name = `Producto inventario ${suffix}`;
    const token = await apiToken(request, ADMIN.email);

    // Datos maestros reales: cliente y depósito del seed; producto nuevo por API.
    const customers = await apiGet<
      Page_<{ id: string; business_name: string }>
    >(request, token, `/customers?q=${encodeURIComponent(ANDINA.customer)}`);
    const andina = customers.items.find(
      (c) => c.business_name === ANDINA.customer,
    )!;
    const warehouses = await apiGet<Page_<{ id: string; code: string }>>(
      request,
      token,
      "/warehouses?q=DEP-CENTRAL",
    );
    const central = warehouses.items.find((w) => w.code === "DEP-CENTRAL")!;
    expect(central, "seed demo: depósito DEP-CENTRAL").toBeTruthy();
    const created = await request.post(`${API}/products`, {
      headers: { Authorization: `Bearer ${token}` },
      data: { customer_id: andina.id, sku, name, unit_of_measure: "UNIT" },
    });
    expect(created.status()).toBe(201);
    const product = (await created.json()) as { id: string };

    await login(page, ADMIN);

    // Depósitos y ubicaciones visibles para el usuario interno (seed).
    await page.goto("/depositos");
    await expect(page.getByText("DEP-CENTRAL").first()).toBeVisible();

    // 1) Orden de recepción por la interfaz.
    await page.goto("/ordenes-recepcion/nueva");
    const form = page.getByRole("form", { name: "Orden de recepción" });
    await form
      .getByLabel("Cliente", { exact: true })
      .selectOption({ label: ANDINA.customer });
    await form.getByLabel("Depósito", { exact: true }).selectOption(central.id);
    await form
      .getByLabel("Proveedor", { exact: true })
      .fill(`Proveedor e2e ${suffix}`);
    const line = page.getByRole("group", { name: "Línea 1" });
    await line.getByLabel("Buscar producto de la línea 1").fill(sku);
    const picker = line.getByLabel("Producto", { exact: true });
    await expect(picker.locator(`option[value="${product.id}"]`)).toHaveCount(
      1,
    );
    await picker.selectOption(product.id);
    await line.getByLabel("Cantidad esperada").fill("10");
    await form.getByRole("button", { name: "Crear orden" }).click();
    const orderHeading = page.getByRole("heading", {
      level: 1,
      name: /^REC-\d{6,}$/,
    });
    await expect(orderHeading).toBeVisible();
    const orderNumber = (await orderHeading.innerText()).trim();
    const orderId = page.url().split("/ordenes-recepcion/")[1];

    // 2) Recepción parcial: 6 buenas + 2 dañadas (quedan 2 pendientes).
    await page.getByRole("link", { name: "Registrar recepción" }).click();
    const receiptForm = page.getByRole("form", { name: "Registrar recepción" });
    await expect(
      receiptForm.getByLabel("Ubicación de recepción"),
    ).not.toHaveValue("");
    const receiptLine = receiptForm.getByRole("group", {
      name: `${sku} — ${name}`,
    });
    await receiptLine.getByLabel("Cantidad buena").fill("6");
    await receiptLine.getByLabel("Cantidad dañada").fill("2");
    // El frontend genera el encabezado Idempotency-Key (obligatorio en el backend).
    const receiptRequest = page.waitForRequest(
      (req) =>
        req.method() === "POST" &&
        /\/receipt-orders\/[^/]+\/receipts$/.test(req.url()),
    );
    await receiptForm
      .getByRole("button", { name: "Confirmar recepción" })
      .click();
    expect((await receiptRequest).headers()["idempotency-key"]).toMatch(
      /^[A-Za-z0-9_-]{8,64}$/,
    );
    await expect(
      page.getByRole("heading", { level: 1, name: /^RCP-\d{6,}$/ }),
    ).toBeVisible();

    const order = await apiGet<{
      status: string;
      lines: { pending_quantity: string }[];
    }>(request, token, `/receipt-orders/${orderId}`);
    expect(order.status).toBe("PARTIALLY_RECEIVED");
    expect(order.lines[0].pending_quantity).toBe("2.000");
    const [damaged] = (
      await apiGet<
        Page_<{ number: string; discrepancy_type: string; held_status: string }>
      >(request, token, `/discrepancies?receipt_order_id=${orderId}`)
    ).items;
    expect(damaged.discrepancy_type).toBe("DAMAGED");
    expect(damaged.held_status).toBe("BLOCKED");

    // 3) Inventario: lo dañado es existencia física pero no disponible.
    await page.goto("/inventario");
    await page.getByLabel("Buscar en el inventario").fill(sku);
    await page.getByLabel("Buscar en el inventario").press("Enter");
    const summary = page.getByRole("table", { name: "Resumen de inventario" });
    let row = summary.getByRole("row").filter({ hasText: sku });
    await expect(row).toHaveCount(1);
    expect(await cellUnder(summary, row, "Física")).toBe("8");
    expect(await cellUnder(summary, row, "Disponible")).toBe("6");

    // 4) Discrepancia: se ve y se resuelve dando de baja lo dañado.
    await page.goto("/discrepancias");
    await page
      .getByRole("button", { name: `Resolver ${damaged.number}` })
      .click();
    const dialog = page.getByRole("dialog", {
      name: new RegExp(damaged.number),
    });
    await dialog
      .getByLabel("Resolución")
      .selectOption({ label: "Dar de baja" });
    await dialog
      .getByLabel("Observaciones")
      .fill("Rotura en el transporte (e2e)");
    await dialog.getByRole("button", { name: "Resolver" }).click();
    await expect(dialog).toBeHidden();
    await expect(
      page.getByRole("button", { name: `Resolver ${damaged.number}` }),
    ).toHaveCount(0);

    await page.goto("/inventario");
    await page.getByLabel("Buscar en el inventario").fill(sku);
    await page.getByLabel("Buscar en el inventario").press("Enter");
    row = summary.getByRole("row").filter({ hasText: sku });
    await expect(row).toHaveCount(1);
    await expect.poll(() => cellUnder(summary, row, "Física")).toBe("6");
    expect(await cellUnder(summary, row, "Disponible")).toBe("6");

    // 5) Movimientos del producto: dos ingresos (disponible y bloqueado) y el egreso de la baja.
    await page.goto(`/movimientos?cliente=${andina.id}&producto=${product.id}`);
    const table = page.getByRole("table", { name: "Movimientos" });
    await expect(table.getByRole("row").filter({ hasText: sku })).toHaveCount(
      3,
    );
    const api = await apiGet<
      Page_<{ movement_type: string; quantity: string }>
    >(request, token, `/inventory/movements?product_id=${product.id}`);
    expect(
      api.items.map((m) => `${m.movement_type}:${m.quantity}`).sort(),
    ).toEqual(["ISSUE:2.000", "RECEIPT:2.000", "RECEIPT:6.000"]);
    expect(orderNumber).toMatch(/^REC-/);
  });

  test("bloqueo de ubicación por sentido desde la interfaz", async ({
    page,
    request,
  }) => {
    const suffix =
      `${Date.now()}`.slice(-8) +
      test.info().project.name.slice(0, 1).toUpperCase();
    const code = `E2E${suffix}`;
    const token = await apiToken(request, ADMIN.email);
    const auth = { Authorization: `Bearer ${token}` };
    const warehouses = await apiGet<Page_<{ id: string; code: string }>>(
      request,
      token,
      "/warehouses?q=DEP-CENTRAL",
    );
    const central = warehouses.items.find((w) => w.code === "DEP-CENTRAL")!;
    const createdLocation = await request.post(`${API}/locations`, {
      headers: auth,
      data: {
        warehouse_id: central.id,
        code,
        location_type: "SPECIAL",
        special_purpose: "RETURNS",
        name: `Devoluciones e2e ${suffix}`,
      },
    });
    expect(createdLocation.status()).toBe(201);
    const location = (await createdLocation.json()) as {
      id: string;
      full_code: string;
    };

    try {
      await login(page, ADMIN);
      await page.goto("/ubicaciones");
      await page.getByLabel("Buscar ubicaciones").fill(code);
      await page.getByLabel("Buscar ubicaciones").press("Enter");
      const table = page.getByRole("table", { name: "Ubicaciones" });
      const row = table
        .getByRole("row")
        .filter({ hasText: location.full_code });
      await expect(row).toHaveCount(1);
      await expect(row.getByText("Bloqueada para entrada")).toHaveCount(0);

      // Bloquear entrada (con confirmación).
      await row
        .getByRole("button", { name: `Acciones para ${location.full_code}` })
        .click();
      await page.getByRole("menuitem", { name: "Bloquear entrada" }).click();
      const confirm = page.getByRole("alertdialog");
      await expect(confirm).toContainText(
        `¿Bloquear ${location.full_code} para entrada?`,
      );
      await confirm.getByRole("button", { name: "Bloquear entrada" }).click();
      await expect(confirm).toBeHidden();
      await expect(row.getByText("Bloqueada para entrada")).toBeVisible();
      await expect(row.getByText("Bloqueada para salida")).toHaveCount(0);

      // El backend registra el bloqueo solo para entrada.
      const state = await apiGet<{
        inbound_blocked: boolean;
        outbound_blocked: boolean;
      }>(request, token, `/locations/${location.id}`);
      expect(state).toMatchObject({
        inbound_blocked: true,
        outbound_blocked: false,
      });

      // Bloquear salida y luego desbloquear entrada.
      await row
        .getByRole("button", { name: `Acciones para ${location.full_code}` })
        .click();
      await page.getByRole("menuitem", { name: "Bloquear salida" }).click();
      await page
        .getByRole("alertdialog")
        .getByRole("button", { name: "Bloquear salida" })
        .click();
      await expect(row.getByText("Bloqueada para salida")).toBeVisible();
      await row
        .getByRole("button", { name: `Acciones para ${location.full_code}` })
        .click();
      await page.getByRole("menuitem", { name: "Desbloquear entrada" }).click();
      await page
        .getByRole("alertdialog")
        .getByRole("button", { name: "Desbloquear entrada" })
        .click();
      await expect(row.getByText("Bloqueada para entrada")).toHaveCount(0);
      await expect(row.getByText("Bloqueada para salida")).toBeVisible();
      const after = await apiGet<{
        inbound_blocked: boolean;
        outbound_blocked: boolean;
      }>(request, token, `/locations/${location.id}`);
      expect(after).toMatchObject({
        inbound_blocked: false,
        outbound_blocked: true,
      });
    } finally {
      // Sin borrado físico: se deja la ubicación de prueba inactiva y desbloqueada.
      await request.patch(`${API}/locations/${location.id}`, {
        headers: auth,
        data: { inbound_blocked: false, outbound_blocked: false },
      });
      await request.post(`${API}/locations/${location.id}/disable`, {
        headers: auth,
      });
    }
  });

  test("un usuario de cliente no ve depósitos ni ubicaciones", async ({
    page,
    request,
  }) => {
    await login(page, ANDINA);
    const nav = await openNavigation(page);
    await expect(nav.getByRole("link", { name: "Inventario" })).toBeVisible();
    await expect(nav.getByRole("link", { name: "Depósitos" })).toHaveCount(0);
    await expect(nav.getByRole("link", { name: "Ubicaciones" })).toHaveCount(0);

    // Entrar por URL tampoco funciona (y el backend lo rechaza: 403).
    await page.goto("/depositos");
    await expect(
      page.getByRole("heading", { name: "Sin permisos" }),
    ).toBeVisible();
    const token = await apiToken(request, ANDINA.email);
    const direct = await request.get(`${API}/warehouses`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    expect(direct.status()).toBe(403);
    expect((await direct.json()).error.code).toMatch(
      /^(forbidden|internal_user_required)$/,
    );
  });
});
