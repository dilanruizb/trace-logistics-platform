import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import { ADMIN, ANDINA, DEMO_PASSWORD, login, logout } from "./support/session";

// Etapa 6: transportista -> pedido preparado dividido en dos envíos -> paquetes -> envío preparado ->
// despacho (confirmación con egreso de inventario) -> seguimiento -> el cliente consulta por código ->
// devolución, contra la API real. Requiere `flask seed demo` (DEP-CENTRAL con ubicación DESPACHO).
// La base de la pila persiste entre corridas: cada corrida usa SKU y transportista únicos.
// El pedido se deja preparado por API (es el flujo de la Etapa 5, ya cubierto en orders.spec.ts).

const API = "/api/v1";
const SUPERVISOR = { email: "supervisor@trace.local", name: "Sofía Supervisora" };

interface Page_<T> {
  items: T[];
}

interface Loc {
  id: string;
  full_code: string;
  location_type: string;
  special_purpose: string | null;
  is_active: boolean;
  inbound_blocked: boolean;
  outbound_blocked: boolean;
}

interface ShipmentInfo {
  id: string;
  number: string;
  tracking_code: string;
  status: string;
  dispatch_number: string | null;
  packages_count: number;
  total_weight_kg: string;
}

interface OrderInfo {
  id: string;
  number: string;
  status: string;
  lines: { id: string; picked_quantity: string; shipped_quantity: string; returned_quantity: string }[];
  shipments: { id: string; number: string; status: string }[];
}

async function apiToken(request: APIRequestContext, email: string): Promise<string> {
  const response = await request.post(`${API}/auth/login`, {
    data: { email, password: DEMO_PASSWORD },
  });
  expect(response.ok()).toBeTruthy();
  return (await response.json()).access_token as string;
}

async function apiGet<T>(request: APIRequestContext, token: string, path: string): Promise<T> {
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
  expect(response.ok(), `${path} -> ${response.status()} ${await response.text()}`).toBeTruthy();
  return (await response.json()) as T;
}

async function apiPut<T>(
  request: APIRequestContext,
  token: string,
  path: string,
  data: unknown,
): Promise<T> {
  const response = await request.put(`${API}${path}`, {
    headers: { Authorization: `Bearer ${token}` },
    data,
  });
  expect(response.ok(), `${path} -> ${response.status()} ${await response.text()}`).toBeTruthy();
  return (await response.json()) as T;
}

/** Crea el envío de la mercadería pendiente desde la pantalla del pedido y devuelve su número. */
async function createShipmentFromUi(
  page: Page,
  order: { id: string; number: string },
  carrier: { name: string; service: string },
  quantity: string,
  weight: string,
): Promise<string> {
  await page.goto(`/pedidos/${order.id}`);
  await page.getByRole("button", { name: "Crear envío" }).click();
  const dialog = page.getByRole("dialog", { name: `Crear envío de ${order.number}` });
  const carrierSelect = dialog.getByLabel("Transportista", { exact: true });
  await expect(carrierSelect.locator("option", { hasText: carrier.name })).toHaveCount(1);
  await carrierSelect.selectOption({ label: carrier.name });
  await dialog.getByLabel("Servicio", { exact: true }).selectOption({ index: 1 });
  await dialog.getByRole("button", { name: "Crear envío" }).click();

  await expect(page).toHaveURL(/\/envios\/[^/]+$/);
  const heading = page.getByRole("heading", { level: 1, name: /^ENV-\d{6,}$/ });
  await expect(heading).toBeVisible();
  const number = (await heading.innerText()).trim();
  await expect(page.getByText("Pendiente de despacho", { exact: true }).first()).toBeVisible();
  // Sin paquetes todavía no se puede marcar listo.
  await expect(page.getByRole("button", { name: "Marcar listo" })).toBeDisabled();

  await page.getByRole("button", { name: "Agregar paquete" }).click();
  const pack = page.getByRole("dialog", { name: "Nuevo paquete" });
  await pack.getByLabel("Peso (kg)").fill(weight);
  await pack.getByLabel("Línea del pedido").selectOption({ index: 1 });
  await pack.getByLabel("Cantidad", { exact: true }).fill(quantity);
  await pack.getByRole("button", { name: "Agregar paquete" }).click();
  await expect(pack).toBeHidden();
  await expect(page.getByRole("list", { name: /^Ítems de BUL-\d{6,}$/ })).toBeVisible();
  return number;
}

async function markReadyFromUi(page: Page, number: string) {
  await page.getByRole("button", { name: "Marcar listo" }).click();
  await page
    .getByRole("alertdialog", { name: `¿Marcar ${number} como preparado?` })
    .getByRole("button", { name: "Marcar preparado" })
    .click();
  await expect(page.getByText("Preparado", { exact: true }).first()).toBeVisible();
}

test.describe("Despachos y envíos", () => {
  test("pedido dividido en dos envíos: despacho, seguimiento, consulta del cliente y devolución", async ({
    page,
    request,
  }) => {
    test.setTimeout(240_000);
    const suffix =
      `${Date.now()}`.slice(-7) + test.info().project.name.slice(0, 1).toUpperCase();
    const sku = `E2E-ENV-${suffix}`;
    const carrierCode = `E2E${suffix}`;
    const carrierName = `Transportista e2e ${suffix}`;
    const admin = await apiToken(request, ADMIN.email);
    const supervisor = await apiToken(request, SUPERVISOR.email);
    const andinaToken = await apiToken(request, ANDINA.email);

    // ------------------------------------------------------------ pedido preparado (API)
    const customers = await apiGet<Page_<{ id: string; business_name: string }>>(
      request,
      admin,
      `/customers?q=${encodeURIComponent(ANDINA.customer)}`,
    );
    const andina = customers.items.find((c) => c.business_name === ANDINA.customer)!;
    const warehouses = await apiGet<Page_<{ id: string; code: string }>>(
      request,
      admin,
      "/warehouses?q=DEP-CENTRAL",
    );
    const central = warehouses.items.find((w) => w.code === "DEP-CENTRAL")!;
    expect(central, "seed demo: depósito DEP-CENTRAL").toBeTruthy();
    const locations = await apiGet<Page_<Loc>>(
      request,
      admin,
      `/locations?warehouse_id=${central.id}&page_size=100`,
    );
    const position = locations.items.find(
      (l) =>
        l.location_type === "POSITION" && l.is_active && !l.inbound_blocked && !l.outbound_blocked,
    )!;
    const staging = locations.items.find(
      (l) => l.special_purpose === "DISPATCH" && l.is_active && !l.inbound_blocked,
    )!;
    expect(position && staging, "seed demo: posición y DESPACHO en DEP-CENTRAL").toBeTruthy();
    let returns = locations.items.find((l) => l.special_purpose === "RETURNS" && l.is_active);
    if (!returns) {
      returns = await apiPost<Loc>(request, admin, "/locations", {
        warehouse_id: central.id,
        code: "DEVOLUCIONES",
        location_type: "SPECIAL",
        special_purpose: "RETURNS",
      });
    }

    const product = await apiPost<{ id: string }>(request, admin, "/products", {
      customer_id: andina.id,
      sku,
      name: `Producto envío ${suffix}`,
      unit_of_measure: "UNIT",
    });
    const receiptOrder = await apiPost<{ id: string; lines: { id: string }[] }>(
      request,
      admin,
      "/receipt-orders",
      {
        customer_id: andina.id,
        warehouse_id: central.id,
        supplier_name: `Proveedor e2e ${suffix}`,
        lines: [{ product_id: product.id, expected_quantity: "6" }],
      },
    );
    await apiPost(
      request,
      admin,
      `/receipt-orders/${receiptOrder.id}/receipts`,
      { location_id: position.id, lines: [{ order_line_id: receiptOrder.lines[0].id, quantity: "6" }] },
      { "Idempotency-Key": `e2e-env-${suffix}-${Date.now()}` },
    );
    const solicitud = await apiPost<{ id: string; required_approvals: number }>(
      request,
      andinaToken,
      "/requests",
      {
        request_type: "DISPATCH",
        warehouse_id: central.id,
        destination: {
          recipient_name: `Cliente final ${suffix}`,
          address: "Av. Corrientes 1234",
          city: "Rosario",
          province: "Santa Fe",
          postal_code: "2000",
        },
        lines: [{ product_id: product.id, quantity: "6" }],
      },
    );
    const submitted = await apiPost<{ id: string; required_approvals: number }>(
      request,
      andinaToken,
      `/requests/${solicitud.id}/submit`,
      {},
    );
    for (const token of [supervisor, admin].slice(0, submitted.required_approvals)) {
      await apiPost(request, token, `/requests/${solicitud.id}/approve`, { notes: "OK e2e" });
    }
    const converted = await apiGet<{ status: string; order_id: string }>(
      request,
      admin,
      `/requests/${solicitud.id}`,
    );
    expect(converted.status).toBe("CONVERTED");
    const picking = await apiPost<{ id: string; lines: { id: string; quantity_to_pick: string }[] }>(
      request,
      admin,
      `/orders/${converted.order_id}/picking-orders`,
      { staging_location_id: staging.id },
    );
    await apiPost(request, admin, `/picking-orders/${picking.id}/start`, {});
    for (const line of picking.lines) {
      await apiPost(request, admin, `/picking-orders/${picking.id}/lines/${line.id}/confirm`, {
        picked_quantity: line.quantity_to_pick,
      });
    }
    await apiPost(request, admin, `/picking-orders/${picking.id}/complete`, {});
    const order = await apiGet<OrderInfo>(request, admin, `/orders/${converted.order_id}`);
    expect(order.status).toBe("PICKED");

    // ------------------------------------------------------------ 1) el transportista (UI)
    await login(page, ADMIN);
    await page.goto("/transportistas");
    await expect(page.getByRole("heading", { level: 1, name: "Transportistas" })).toBeVisible();
    await page.getByRole("button", { name: "Nuevo transportista" }).first().click();
    const carrierDialog = page.getByRole("dialog", { name: "Nuevo transportista" });
    await carrierDialog.getByLabel("Código").fill(carrierCode);
    await carrierDialog.getByLabel("Razón social").fill(carrierName);
    await carrierDialog.getByRole("button", { name: "Crear transportista" }).click();
    await expect(carrierDialog).toBeHidden();
    const created = await apiGet<Page_<{ id: string; code: string; name: string }>>(
      request,
      admin,
      `/carriers?q=${carrierCode}`,
    );
    const carrier = created.items.find((c) => c.code === carrierCode)!;
    expect(carrier.name).toBe(carrierName);
    await apiPost(request, admin, `/carriers/${carrier.id}/services`, {
      code: "STD",
      name: "Estándar",
      service_type: "STANDARD",
    });
    await apiPut(request, admin, `/carriers/${carrier.id}/coverage`, {
      coverage: [{ country_code: "AR", province: "Santa Fe" }],
    });
    await page.goto(`/transportistas/${carrier.id}`);
    await expect(page.getByRole("heading", { level: 1, name: carrierName })).toBeVisible();
    await page.getByRole("tab", { name: /^Servicios/ }).click();
    await expect(page.getByRole("table", { name: "Servicios" })).toContainText("Estándar");

    // ------------------------------------------------------------ 2) dos envíos del mismo pedido
    const orderRef = { id: order.id, number: order.number };
    const service = { name: carrierName, service: "Estándar" };
    const first = await createShipmentFromUi(page, orderRef, service, "4", "5,5");
    await markReadyFromUi(page, first);
    const second = await createShipmentFromUi(page, orderRef, service, "2", "1,25");
    await markReadyFromUi(page, second);
    expect(first).not.toBe(second);
    // Todo lo preparado ya está empacado: no se puede crear un tercero.
    await page.goto(`/pedidos/${order.id}`);
    await expect(page.getByRole("button", { name: "Crear envío" })).toHaveCount(0);
    const withShipments = await apiGet<OrderInfo>(request, admin, `/orders/${order.id}`);
    expect(withShipments.status).toBe("PICKED");
    expect(withShipments.shipments.map((s) => s.status)).toEqual(["READY", "READY"]);

    // ------------------------------------------------------------ 3) despacho del primer envío
    await page.goto("/despachos");
    await page.getByRole("button", { name: "Nuevo despacho" }).first().click();
    const dispatchForm = page.getByRole("dialog", { name: "Nuevo despacho" });
    await dispatchForm.getByLabel("Depósito", { exact: true }).selectOption(central.id);
    await dispatchForm.getByLabel("Transportista", { exact: true }).selectOption(carrier.id);
    await dispatchForm.getByLabel("Patente del vehículo").fill("AB123CD");
    const ready = dispatchForm.getByRole("list", { name: "Envíos preparados" });
    await expect(ready).toContainText(first);
    await expect(ready).toContainText(second);
    await ready.getByRole("checkbox", { name: new RegExp(first) }).check();
    await dispatchForm.getByRole("button", { name: "Crear despacho" }).click();
    await expect(page).toHaveURL(/\/despachos\/[^/]+$/);
    const dispatchHeading = page.getByRole("heading", { level: 1, name: /^DSP-\d{6,}$/ });
    await expect(dispatchHeading).toBeVisible();
    const dispatchNumber = (await dispatchHeading.innerText()).trim();
    await expect(page.getByRole("table", { name: "Envíos del despacho" })).toContainText(first);
    await expect(page.getByText("Abierto", { exact: true }).first()).toBeVisible();

    await page.getByRole("button", { name: "Confirmar despacho" }).first().click();
    await page
      .getByRole("dialog", { name: `¿Confirmar ${dispatchNumber}?` })
      .getByRole("button", { name: "Confirmar despacho" })
      .click();
    await expect(page.getByText("Confirmado", { exact: true }).first()).toBeVisible();
    await expect(page.getByRole("table", { name: "Envíos del despacho" })).toContainText(
      "Despachado",
    );

    // El inventario y el pedido reflejan el despacho parcial.
    const afterDispatch = await apiGet<OrderInfo>(request, admin, `/orders/${order.id}`);
    expect(afterDispatch.status).toBe("PARTIALLY_SHIPPED");
    expect(afterDispatch.lines[0]).toMatchObject({
      picked_quantity: "6.000",
      shipped_quantity: "4.000",
    });
    const summary = await apiGet<Page_<{ physical_quantity: string; outbound_in_transit_quantity: string }>>(
      request,
      admin,
      `/inventory/summary?product_id=${product.id}&warehouse_id=${central.id}`,
    );
    expect(summary.items).toEqual([
      expect.objectContaining({ physical_quantity: "2.000", outbound_in_transit_quantity: "4.000" }),
    ]);
    const outMoves = await apiGet<Page_<{ quantity: string; reference_number: string }>>(
      request,
      admin,
      `/inventory/movements?product_id=${product.id}&movement_type=SHIPMENT_OUT`,
    );
    expect(outMoves.items).toEqual([
      expect.objectContaining({ quantity: "4.000", reference_number: first }),
    ]);

    // Manifiesto imprimible.
    await page.getByRole("link", { name: "Manifiesto" }).click();
    await expect(page).toHaveURL(/\/manifiesto$/);
    await expect(page.getByText(first).first()).toBeVisible();
    await expect(page.getByText("AB123CD").first()).toBeVisible();

    // ------------------------------------------------------------ 4) seguimiento
    const shipments = await apiGet<Page_<ShipmentInfo>>(
      request,
      admin,
      `/shipments?order_id=${order.id}&page_size=10`,
    );
    const dispatched = shipments.items.find((s) => s.number === first)!;
    const pending = shipments.items.find((s) => s.number === second)!;
    expect(dispatched.status).toBe("DISPATCHED");
    expect(pending.status).toBe("READY");

    await page.goto(`/envios/${dispatched.id}`);
    await page.getByRole("button", { name: "Registrar evento" }).click();
    const eventDialog = page.getByRole("dialog", { name: `Registrar evento de ${first}` });
    await eventDialog.getByLabel("Tipo de evento").selectOption("IN_TRANSIT");
    await eventDialog.getByLabel("Ubicación declarada").fill("Centro de distribución Rosario");
    await eventDialog.getByRole("button", { name: "Registrar evento" }).click();
    await expect(eventDialog).toBeHidden();
    await expect(page.getByText("En tránsito", { exact: true }).first()).toBeVisible();
    await expect(page.getByText("Centro de distribución Rosario").first()).toBeVisible();
    // Un envío sin despachar no admite eventos de seguimiento (el botón no se ofrece).
    await page.goto(`/envios/${pending.id}`);
    await expect(page.getByRole("button", { name: "Registrar evento" })).toHaveCount(0);
    await logout(page, ADMIN);

    // ------------------------------------------------------------ 5) el cliente consulta
    await login(page, ANDINA);
    await page.goto(`/seguimiento/${dispatched.tracking_code}`);
    await expect(page.getByText(first).first()).toBeVisible();
    await expect(page.getByText("En tránsito", { exact: true }).first()).toBeVisible();
    await page.goto(`/envios/${dispatched.id}`);
    await expect(page.getByRole("heading", { level: 1, name: first })).toBeVisible();
    await expect(page.getByRole("button", { name: "Registrar evento" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Devolver" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Cancelar envío" })).toHaveCount(0);
    // Los clientes no ven despachos ni transportistas.
    const forbidden = await request.get(`${API}/dispatches`, {
      headers: { Authorization: `Bearer ${andinaToken}` },
    });
    expect(forbidden.status()).toBe(403);
    expect((await forbidden.json()).error.code).toBe("internal_user_required");
    await logout(page, ANDINA);

    // ------------------------------------------------------------ 6) devolución
    await login(page, ADMIN);
    await page.goto(`/envios/${dispatched.id}`);
    await page.getByRole("button", { name: "Devolver" }).click();
    const returnDialog = page.getByRole("dialog", { name: `¿Devolver ${first}?` });
    await returnDialog
      .getByLabel("Ubicación de devoluciones")
      .selectOption(returns.id);
    await returnDialog.getByLabel("Motivo", { exact: true }).fill("Destinatario ausente");
    await returnDialog.getByRole("button", { name: "Registrar devolución" }).click();
    await expect(returnDialog).toBeHidden();
    await expect(page.getByText("Devuelto", { exact: true }).first()).toBeVisible();

    const afterReturn = await apiGet<OrderInfo>(request, admin, `/orders/${order.id}`);
    expect(afterReturn.lines[0]).toMatchObject({
      shipped_quantity: "4.000",
      returned_quantity: "4.000",
    });
    const back = await apiGet<
      Page_<{ quantity: string; to_status: string; to_location_id: string; reference_number: string }>
    >(request, admin, `/inventory/movements?product_id=${product.id}&movement_type=RETURN_IN`);
    expect(back.items).toEqual([
      expect.objectContaining({
        quantity: "4.000",
        to_status: "INSPECTION",
        to_location_id: returns.id,
        reference_number: first,
      }),
    ]);
    const finalSummary = await apiGet<
      Page_<{ outbound_in_transit_quantity: string; inspection_quantity: string; physical_quantity: string }>
    >(request, admin, `/inventory/summary?product_id=${product.id}&warehouse_id=${central.id}`);
    expect(finalSummary.items).toEqual([
      expect.objectContaining({
        outbound_in_transit_quantity: "0.000",
        inspection_quantity: "4.000",
        physical_quantity: "6.000",
      }),
    ]);
  });
});
