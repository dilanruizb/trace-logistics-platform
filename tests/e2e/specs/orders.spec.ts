import {
  expect,
  test,
  type APIRequestContext,
  type Page,
} from "@playwright/test";

import { ADMIN, ANDINA, DEMO_PASSWORD, login, logout } from "./support/session";

// Etapa 5: solicitud del cliente -> aprobación -> pedido reservado -> preparación con faltante ->
// cierre del faltante -> listo para despacho, contra la API real.
// Requiere `flask seed demo` (clientes, usuarios y depósito DEP-CENTRAL con su ubicación DESPACHO).
// La base de la pila persiste entre corridas: cada corrida usa un producto con SKU único.

const API = "/api/v1";
const SUPERVISOR = { email: "supervisor@trace.local", name: "Sofía Supervisora" };

interface Page_<T> {
  items: T[];
}

interface RequestInfo {
  id: string;
  number: string;
  status: string;
  required_approvals: number;
  approvals: { approver: { id: string } | null; counts: boolean }[];
  order_id: string | null;
}

interface OrderInfo {
  id: string;
  number: string;
  status: string;
  ready_for_dispatch: boolean;
  lines: {
    approved_quantity: string;
    reserved_quantity: string;
    picked_quantity: string;
    short_quantity: string;
  }[];
}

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

async function apiPost<T>(
  request: APIRequestContext,
  token: string,
  path: string,
  data: unknown,
  extraHeaders: Record<string, string> = {},
): Promise<T> {
  const response = await request.post(`${API}${path}`, {
    headers: { Authorization: `Bearer ${token}`, ...extraHeaders },
    data,
  });
  expect(
    response.ok(),
    `${path} -> ${response.status()} ${await response.text()}`,
  ).toBeTruthy();
  return (await response.json()) as T;
}

/** Aprueba desde la pantalla de decisión (`/aprobaciones/:id`) con el usuario logueado. */
async function approveFromUi(page: Page, requestId: string) {
  await page.goto(`/aprobaciones/${requestId}`);
  const form = page.getByRole("form", { name: "Decisión de aprobación" });
  await expect(form.getByRole("table", { name: "Líneas a aprobar" })).toBeVisible();
  await form.getByLabel("Notas de la decisión").fill("Aprobado en e2e");
  await form.getByRole("button", { name: "Aprobar" }).click();
  await expect(page).toHaveURL(new RegExp(`/solicitudes/${requestId}$`));
}

test.describe("Pedidos", () => {
  test("solicitud del cliente, aprobación, preparación con faltante y pedido listo para despacho", async ({
    page,
    request,
  }) => {
    test.setTimeout(180_000);
    const suffix =
      `${Date.now()}`.slice(-8) +
      test.info().project.name.slice(0, 1).toUpperCase();
    const sku = `E2E-PED-${suffix}`;
    const name = `Producto pedido ${suffix}`;
    const token = await apiToken(request, ADMIN.email);

    // ---------------------------------------------------------------- stock por API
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
    const locations = await apiGet<
      Page_<{
        id: string;
        full_code: string;
        location_type: string;
        special_purpose: string | null;
        is_active: boolean;
        inbound_blocked: boolean;
        outbound_blocked: boolean;
      }>
    >(request, token, `/locations?warehouse_id=${central.id}&page_size=100`);
    const position = locations.items.find(
      (l) =>
        l.location_type === "POSITION" &&
        l.is_active &&
        !l.inbound_blocked &&
        !l.outbound_blocked,
    )!;
    expect(position, "posición libre en DEP-CENTRAL").toBeTruthy();
    const dispatch = locations.items.find(
      (l) => l.special_purpose === "DISPATCH" && l.is_active && !l.inbound_blocked,
    )!;
    expect(dispatch, "seed demo: DEP-CENTRAL/DESPACHO").toBeTruthy();

    const product = await apiPost<{ id: string }>(request, token, "/products", {
      customer_id: andina.id,
      sku,
      name,
      unit_of_measure: "UNIT",
    });
    const receiptOrder = await apiPost<{
      id: string;
      lines: { id: string }[];
    }>(request, token, "/receipt-orders", {
      customer_id: andina.id,
      warehouse_id: central.id,
      supplier_name: `Proveedor e2e ${suffix}`,
      lines: [{ product_id: product.id, expected_quantity: "4" }],
    });
    await apiPost(
      request,
      token,
      `/receipt-orders/${receiptOrder.id}/receipts`,
      {
        location_id: position.id,
        lines: [{ order_line_id: receiptOrder.lines[0].id, quantity: "4" }],
      },
      { "Idempotency-Key": `e2e-ped-${suffix}-${Date.now()}` },
    );

    // ---------------------------------------------------------------- 1) el cliente pide
    await login(page, ANDINA);
    await page.goto("/solicitudes/nueva");
    const form = page.getByRole("form", { name: "Solicitud" });
    await form
      .getByLabel("Tipo de solicitud", { exact: true })
      .selectOption("DISPATCH");
    const warehouse = form.getByLabel("Depósito", { exact: true });
    await expect(warehouse.locator(`option[value="${central.id}"]`)).toHaveCount(1);
    await warehouse.selectOption(central.id);
    await form
      .getByLabel("Destinatario", { exact: true })
      .fill(`Cliente final ${suffix}`);
    await form
      .getByLabel("Dirección", { exact: true })
      .fill("Av. Corrientes 1234");
    const line = form.getByRole("group", { name: "Línea 1" });
    await line.getByLabel("Buscar producto de la línea 1").fill(sku);
    const picker = line.getByLabel("Producto", { exact: true });
    await expect(picker.locator(`option[value="${product.id}"]`)).toHaveCount(1);
    await picker.selectOption(product.id);
    await line.getByLabel("Cantidad", { exact: true }).fill("4");
    await form.getByRole("button", { name: "Guardar borrador" }).click();

    const requestHeading = page.getByRole("heading", {
      level: 1,
      name: /^SOL-\d{6,}$/,
    });
    await expect(requestHeading).toBeVisible();
    const requestId = page.url().split("/solicitudes/")[1];
    await expect(page.getByText("Borrador", { exact: true }).first()).toBeVisible();

    await page.getByRole("button", { name: "Enviar a aprobación" }).click();
    await page
      .getByRole("alertdialog")
      .getByRole("button", { name: "Enviar" })
      .click();
    await expect(
      page.getByText("Pendiente de aprobación", { exact: true }).first(),
    ).toBeVisible();
    // El cliente no decide sobre su solicitud (solo internos).
    await expect(page.getByRole("link", { name: "Revisar y decidir" })).toHaveCount(0);

    const submitted = await apiGet<RequestInfo>(
      request,
      token,
      `/requests/${requestId}`,
    );
    expect(submitted.status).toBe("SUBMITTED");
    expect(
      submitted.required_approvals,
      "la política vigente debe pedir 1 o 2 aprobaciones",
    ).toBeLessThanOrEqual(2);
    await logout(page, ANDINA);

    // ---------------------------------------------------------------- 2) aprobación interna
    await login(page, SUPERVISOR);
    await approveFromUi(page, requestId);
    if (submitted.required_approvals === 2) {
      await expect(
        page.getByText("Pendiente de aprobación", { exact: true }).first(),
      ).toBeVisible();
      await logout(page, SUPERVISOR);
      await login(page, ADMIN);
      await approveFromUi(page, requestId);
      await logout(page, ADMIN);
      await login(page, SUPERVISOR);
    }
    const converted = await apiGet<RequestInfo>(
      request,
      token,
      `/requests/${requestId}`,
    );
    expect(converted.status).toBe("CONVERTED");
    const orderId = converted.order_id!;

    // ---------------------------------------------------------------- 3) pedido reservado
    await page.goto(`/pedidos/${orderId}`);
    const orderHeading = page.getByRole("heading", {
      level: 1,
      name: /^PED-\d{6,}$/,
    });
    await expect(orderHeading).toBeVisible();
    const orderNumber = (await orderHeading.innerText()).trim();
    await expect(page.getByText("Reservado", { exact: true }).first()).toBeVisible();
    await expect(page.getByRole("table", { name: "Líneas del pedido" })).toContainText(sku);

    // ---------------------------------------------------------------- 4) preparación con faltante
    await page.getByRole("button", { name: "Crear orden de preparación" }).click();
    const create = page.getByRole("dialog", { name: `Preparar ${orderNumber}` });
    const staging = create.getByLabel("Ubicación de despacho", { exact: true });
    await expect(staging.locator(`option[value="${dispatch.id}"]`)).toHaveCount(1);
    await staging.selectOption(dispatch.id);
    await create.getByRole("button", { name: "Crear orden de preparación" }).click();
    await expect(page).toHaveURL(/\/preparacion\/[^/]+$/);
    await expect(
      page.getByRole("heading", { level: 1, name: /^PICK-\d{6,}$/ }),
    ).toBeVisible();

    await page.getByRole("button", { name: "Iniciar preparación" }).click();
    await page
      .getByRole("alertdialog")
      .getByRole("button", { name: "Iniciar" })
      .click();
    await page.getByRole("button", { name: "Confirmar línea 1" }).click();
    const pick = page.getByRole("dialog", { name: "Confirmar línea 1" });
    await pick.getByLabel("Cantidad recogida").fill("3");
    await pick
      .getByLabel("Motivo de la diferencia", { exact: true })
      .selectOption({ label: "No se encontró" });
    await pick
      .getByLabel("Notas de la diferencia")
      .fill("Falta una unidad en la posición");
    await pick.getByRole("button", { name: "Confirmar", exact: true }).click();
    await expect(pick).toBeHidden();
    await expect(
      page.getByRole("listitem", { name: "Línea 1" }),
    ).toContainText("faltante 1");

    await page.getByRole("button", { name: "Completar", exact: true }).click();
    const completed = page.waitForResponse(
      (response) =>
        /\/picking-orders\/[^/]+\/complete$/.test(response.url()) &&
        response.request().method() === "POST",
    );
    await page
      .getByRole("alertdialog")
      .getByRole("button", { name: "Completar" })
      .click();
    expect((await completed).ok()).toBe(true);
    await expect(page.getByText("Completada", { exact: true }).first()).toBeVisible();

    // ---------------------------------------------------------------- 5) cierre del faltante
    await page.goto(`/pedidos/${orderId}`);
    await expect(
      page.getByText("Preparado parcial", { exact: true }).first(),
    ).toBeVisible();
    await page.getByRole("button", { name: "Cerrar faltantes" }).click();
    const closeShort = page.getByRole("dialog", {
      name: `Cerrar faltantes de ${orderNumber}`,
    });
    await closeShort.getByLabel("Motivo").fill("Faltante de picking aceptado");
    await closeShort.getByRole("button", { name: "Cerrar faltante" }).click();
    await expect(closeShort).toBeHidden();
    await expect(page.getByText("Preparado", { exact: true }).first()).toBeVisible();
    // Falta revisar la diferencia de picking.
    await expect(
      page.getByText("Todavía no está listo para despacho"),
    ).toBeVisible();

    // ---------------------------------------------------------------- 6) revisión de la diferencia
    await page.goto("/diferencias-picking");
    await page
      .getByRole("button", { name: `Revisar diferencia de ${sku} — ${name}` })
      .click();
    const review = page.getByRole("dialog", { name: "Revisar diferencia de picking" });
    await review.getByLabel("Notas de la revisión").fill("Faltante verificado en e2e");
    await review.getByRole("button", { name: "Marcar como revisada" }).click();
    await expect(review).toBeHidden();

    // ---------------------------------------------------------------- 7) listo para despacho
    await page.goto(`/pedidos/${orderId}`);
    await expect(
      page.getByText("Listo para despacho", { exact: true }).first(),
    ).toBeVisible();
    await expect(page.getByRole("list", { name: "Controles de despacho" })).toBeVisible();
    await expect(
      page.getByRole("list", { name: "Controles de despacho" }).getByLabel("Pendiente"),
    ).toHaveCount(0);

    const order = await apiGet<OrderInfo>(request, token, `/orders/${orderId}`);
    expect(order.status).toBe("PICKED");
    expect(order.ready_for_dispatch).toBe(true);
    expect(order.lines[0]).toMatchObject({
      approved_quantity: "4.000",
      picked_quantity: "3.000",
      short_quantity: "1.000",
    });
    const readiness = await apiGet<{ ready: boolean }>(
      request,
      token,
      `/orders/${orderId}/dispatch-readiness`,
    );
    expect(readiness.ready).toBe(true);
    const staged = await apiGet<
      Page_<{ quantity: string; reserved_quantity: string }>
    >(
      request,
      token,
      `/inventory/balances?product_id=${product.id}&location_id=${dispatch.id}`,
    );
    expect(staged.items).toEqual([
      expect.objectContaining({ quantity: "3.000", reserved_quantity: "3.000" }),
    ]);

    // El cliente ve su pedido preparado, sin órdenes de preparación.
    const customerToken = await apiToken(request, ANDINA.email);
    const seen = await apiGet<OrderInfo & { picking_orders: unknown[] }>(
      request,
      customerToken,
      `/orders/${orderId}`,
    );
    expect(seen.status).toBe("PICKED");
    expect(seen.picking_orders).toEqual([]);
  });
});
