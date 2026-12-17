import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import { ADMIN, ANDINA, DEMO_PASSWORD, login, logout } from "./support/session";

// Etapa 7: envío despachado y en reparto -> entrega parcial con firma y foto (UI) -> reprogramación (UI) ->
// entrega final con firma (UI) -> el cliente ve el resultado y las evidencias en solo lectura, contra la API real.
// Requiere `flask seed demo` (DEP-CENTRAL con ubicación DESPACHO). La base de la pila persiste entre corridas:
// cada corrida usa SKU y transportista únicos. El pedido, el envío y el despacho se dejan listos por API (flujos de
// las Etapas 5 y 6, ya cubiertos en orders.spec.ts y shipments.spec.ts).

const API = "/api/v1";
const SUPERVISOR = { email: "supervisor@trace.local", name: "Sofía Supervisora" };

// PNG de 1x1 píxel (la foto de la entrega).
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
  "base64",
);

interface Page_<T> {
  items: T[];
}

interface Loc {
  id: string;
  special_purpose: string | null;
  location_type: string;
  is_active: boolean;
  inbound_blocked: boolean;
  outbound_blocked: boolean;
}

interface Attempt {
  id: string;
  attempt_number: number;
  result: string;
  evidences: { id: string; evidence_type: string; voided: boolean }[];
}

interface DeliveryInfo {
  shipment: { id: string; number: string; tracking_code: string; status: string };
  attempts_used: number;
  attempts: Attempt[];
  items: { delivered_quantity: string; pending_quantity: string }[];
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

/** Dibuja un trazo en el canvas de firma y lo adjunta con «Usar firma». */
async function signOnCanvas(page: Page) {
  const canvas = page.getByRole("img", { name: /^Área de firma/ });
  await canvas.scrollIntoViewIfNeeded();
  const box = (await canvas.boundingBox())!;
  expect(box).toBeTruthy();
  await page.mouse.move(box.x + box.width * 0.2, box.y + box.height * 0.5);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.4, box.y + box.height * 0.2, { steps: 5 });
  await page.mouse.move(box.x + box.width * 0.6, box.y + box.height * 0.8, { steps: 5 });
  await page.mouse.move(box.x + box.width * 0.8, box.y + box.height * 0.4, { steps: 5 });
  await page.mouse.up();
  await page.getByRole("button", { name: "Usar firma" }).click();
  await expect(page.getByText("Firma adjuntada.")).toBeVisible();
}

/** Envía el formulario y espera la respuesta de la API antes de seguir (la acción luego navega). */
async function submitAttempt(page: Page) {
  const response = page.waitForResponse(
    (r) => /\/shipments\/[^/]+\/delivery-attempts$/.test(r.url()) && r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Registrar resultado" }).click();
  const result = await response;
  expect(result.status(), await result.text()).toBe(201);
  return (await result.json()) as Attempt;
}

test.describe("Entregas y evidencias", () => {
  test("entrega parcial con firma y foto, reprogramación, entrega final y consulta del cliente", async ({
    page,
    request,
  }) => {
    test.setTimeout(240_000);
    const suffix =
      `${Date.now()}`.slice(-7) + test.info().project.name.slice(0, 1).toUpperCase();
    const sku = `E2E-ENT-${suffix}`;
    const carrierCode = `EE${suffix}`;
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

    const product = await apiPost<{ id: string }>(request, admin, "/products", {
      customer_id: andina.id,
      sku,
      name: `Producto entrega ${suffix}`,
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
      { "Idempotency-Key": `e2e-ent-${suffix}-${Date.now()}` },
    );
    const solicitud = await apiPost<{ id: string }>(request, andinaToken, "/requests", {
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
    });
    const submitted = await apiPost<{ required_approvals: number }>(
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
    const order = await apiGet<{ id: string; status: string; lines: { id: string }[] }>(
      request,
      admin,
      `/orders/${converted.order_id}`,
    );
    expect(order.status).toBe("PICKED");

    // ------------------------------------------------------------ envío en reparto (API)
    const carrier = await apiPost<{ id: string }>(request, admin, "/carriers", {
      code: carrierCode,
      name: `Transportista entregas ${suffix}`,
    });
    const service = await apiPost<{ id: string }>(request, admin, `/carriers/${carrier.id}/services`, {
      code: "STD",
      name: "Estándar",
      service_type: "STANDARD",
    });
    await apiPut(request, admin, `/carriers/${carrier.id}/coverage`, {
      coverage: [{ country_code: "AR", province: "Santa Fe" }],
    });
    const shipment = await apiPost<{ id: string; number: string; tracking_code: string }>(
      request,
      admin,
      `/orders/${order.id}/shipments`,
      { carrier_id: carrier.id, carrier_service_id: service.id },
    );
    // Dos paquetes de 3: permite una entrega parcial por ítem.
    for (let i = 0; i < 2; i += 1) {
      await apiPost(request, admin, `/shipments/${shipment.id}/packages`, {
        package_type: "BOX",
        weight_kg: "2.5",
        items: [{ order_line_id: order.lines[0].id, quantity: "3" }],
      });
    }
    await apiPost(request, admin, `/shipments/${shipment.id}/mark-ready`, {});
    const dispatch = await apiPost<{ id: string }>(request, admin, "/dispatches", {
      warehouse_id: central.id,
      carrier_id: carrier.id,
      shipment_ids: [shipment.id],
    });
    await apiPost(request, admin, `/dispatches/${dispatch.id}/confirm`, {});
    for (const status of ["IN_TRANSIT", "OUT_FOR_DELIVERY"]) {
      await apiPost(request, admin, `/shipments/${shipment.id}/tracking-events`, { status });
    }

    // ------------------------------------------------------------ 1) la cola de entregas (UI)
    await login(page, ADMIN);
    await page.goto("/entregas");
    await expect(page.getByRole("heading", { level: 1, name: "Entregas" })).toBeVisible();
    await page.getByLabel("Buscar entregas").fill(shipment.tracking_code);
    const card = page.getByRole("listitem", { name: `Envío ${shipment.number}` });
    await expect(card).toBeVisible();
    await expect(card).toContainText("Pendiente: 6");
    await card.getByRole("link", { name: "Registrar entrega" }).click();
    await expect(page).toHaveURL(new RegExp(`/entregas/${shipment.id}$`));
    await expect(page.getByRole("heading", { level: 1, name: shipment.number })).toBeVisible();
    const itemsTable = page.getByRole("table", { name: "Ítems de la entrega" });
    await expect(itemsTable).toContainText(sku);

    // ------------------------------------------------------------ 2) entrega parcial con firma y foto
    const form = page.getByRole("form", { name: "Registrar resultado de entrega" });
    await form.getByLabel("Resultado", { exact: true }).selectOption("PARTIAL");
    await form.getByLabel("Nombre del receptor").fill("María Receptora");
    await form.getByLabel("Documento", { exact: true }).fill("30111222");
    await form
      .getByLabel("Motivo de lo no entregado")
      .selectOption({ label: "Destinatario ausente" });
    await form.getByLabel(new RegExp(`^Entregado de ${sku} \\(BUL-`)).first().fill("3");
    // Sin evidencia no se registra: el formulario avisa y no llama a la API.
    await form.getByRole("button", { name: "Registrar resultado" }).click();
    await expect(form.getByRole("alert").filter({ hasText: /al menos una foto o la firma/i }).first()).toBeVisible();
    await form.getByLabel("Tomar o elegir una foto").setInputFiles({
      name: "fachada.png",
      mimeType: "image/png",
      buffer: PNG,
    });
    await expect(form.getByRole("list", { name: "Archivos adjuntos" })).toContainText("fachada.png");
    await signOnCanvas(page);
    await form.getByLabel("Lugar de la entrega").fill("Portería del edificio");
    await form.getByLabel("Latitud declarada").fill("-32.9442");
    await form.getByLabel("Longitud declarada").fill("-60.6505");
    await expect(form).toContainText("declarada");
    const partial = await submitAttempt(page);
    expect(partial.result).toBe("PARTIAL");
    expect(partial.evidences.map((e) => e.evidence_type).sort()).toEqual(["PHOTO", "SIGNATURE"]);
    await expect(page.getByText("Resultado registrado")).toBeVisible();
    await expect(page.getByText("Entrega parcial").first()).toBeVisible();
    const afterPartial = await apiGet<DeliveryInfo>(request, admin, `/shipments/${shipment.id}/delivery`);
    expect(afterPartial.shipment.status).toBe("FAILED_DELIVERY");
    expect(afterPartial.items.map((i) => i.delivered_quantity).sort()).toEqual(["0.000", "3.000"]);
    expect(afterPartial.items.map((i) => i.pending_quantity).sort()).toEqual(["0.000", "3.000"]);
    const attemptsList = page.getByRole("list", { name: "Intentos de entrega" });
    await expect(attemptsList).toContainText("María Receptora");
    await expect(attemptsList.getByRole("button", { name: "Descargar fachada.png" })).toBeVisible();
    // Con un pendiente en FAILED_DELIVERY ya no se ofrece registrar hasta reprogramar.
    await expect(page.getByRole("form", { name: "Registrar resultado de entrega" })).toHaveCount(0);

    // ------------------------------------------------------------ 3) reprogramación
    await page.getByRole("button", { name: "Reprogramar", exact: true }).click();
    const reschedule = page.getByRole("dialog", { name: `Reprogramar ${shipment.number}` });
    await reschedule.getByLabel("Nueva fecha de entrega").fill("2099-03-04");
    await reschedule.getByLabel("Motivo").fill("El destinatario pidió otro día");
    const rescheduled = page.waitForResponse(
      (r) => /\/shipments\/[^/]+\/reschedule$/.test(r.url()) && r.request().method() === "POST",
    );
    await reschedule.getByRole("button", { name: "Reprogramar", exact: true }).click();
    expect((await rescheduled).status()).toBe(200);
    await expect(reschedule).toBeHidden();
    await expect(page.getByRole("form", { name: "Registrar resultado de entrega" })).toBeVisible();
    const afterReschedule = await apiGet<DeliveryInfo>(request, admin, `/shipments/${shipment.id}/delivery`);
    expect(afterReschedule.shipment.status).toBe("OUT_FOR_DELIVERY");

    // ------------------------------------------------------------ 4) entrega final (solo lo pendiente)
    const finalForm = page.getByRole("form", { name: "Registrar resultado de entrega" });
    await finalForm.getByLabel("Nombre del receptor").fill("Pedro Portero");
    await signOnCanvas(page);
    const final = await submitAttempt(page);
    expect(final.result).toBe("DELIVERED");
    expect(final.attempt_number).toBe(2);
    await expect(page.getByText("Resultado registrado")).toBeVisible();
    const done = await apiGet<DeliveryInfo>(request, admin, `/shipments/${shipment.id}/delivery`);
    expect(done.shipment.status).toBe("DELIVERED");
    expect(done.attempts).toHaveLength(2); // attempts_used cuenta solo los fallidos/parciales
    expect(done.attempts_used).toBe(1);
    expect(done.items.every((i) => i.pending_quantity === "0.000")).toBe(true);
    await expect(page.getByRole("form", { name: "Registrar resultado de entrega" })).toHaveCount(0);
    await expect(page.getByRole("list", { name: "Intentos de entrega" })).toContainText("Pedro Portero");
    // El pedido refleja el envío entregado en su historial.
    const history = await apiGet<Page_<{ event_type: string }>>(
      request,
      admin,
      `/orders/${order.id}/history`,
    );
    expect(history.items.filter((e) => e.event_type === "shipment_delivered")).toHaveLength(2);

    // ------------------------------------------------------------ 5) el cliente: solo lectura
    await logout(page, ADMIN);
    await login(page, ANDINA);
    await page.goto(`/entregas/${shipment.id}`);
    await expect(page.getByRole("heading", { level: 1, name: shipment.number })).toBeVisible();
    const customerAttempts = page.getByRole("list", { name: "Intentos de entrega" });
    await expect(customerAttempts).toContainText("María Receptora");
    await expect(customerAttempts).toContainText("Pedro Portero");
    await expect(customerAttempts.getByRole("button", { name: "Descargar fachada.png" })).toBeVisible();
    await expect(page.getByRole("form", { name: "Registrar resultado de entrega" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Reprogramar", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: /^Anular / })).toHaveCount(0);
    await expect(page.getByRole("button", { name: /Devolver/ })).toHaveCount(0);
    // La API tampoco deja escribir al cliente ni expone notas ni quién registró.
    const attempt = done.attempts[0];
    const asCustomer = await apiGet<{ notes: string | null; recorded_by: unknown }>(
      request,
      andinaToken,
      `/delivery-attempts/${attempt.id}`,
    );
    expect(asCustomer.notes).toBeNull();
    expect(asCustomer.recorded_by).toBeNull();
    const forbidden = await request.post(`${API}/shipments/${shipment.id}/reschedule`, {
      headers: { Authorization: `Bearer ${andinaToken}` },
      data: { scheduled_for: "2099-05-05" },
    });
    expect(forbidden.status()).toBe(403);
    const download = await request.get(
      `${API}/delivery-attempts/${attempt.id}/evidences/${attempt.evidences[0].id}/download`,
      { headers: { Authorization: `Bearer ${andinaToken}` } },
    );
    expect(download.status()).toBe(200);
    expect(download.headers()["cache-control"]).toBe("private, no-store");
    expect(download.headers()["x-content-type-options"]).toBe("nosniff");
    // El seguimiento por código muestra el envío entregado.
    await page.goto(`/seguimiento/${shipment.tracking_code}`);
    await expect(page.getByText(shipment.number).first()).toBeVisible();
    await expect(page.getByText("Entregado").first()).toBeVisible();
  });
});
