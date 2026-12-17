import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import { ADMIN, ANDINA, DEMO_PASSWORD, login, logout } from "./support/session";

// Etapa 8: incidencia reportada desde un pedido (UI) -> asignación -> comentario interno y público -> evidencia ->
// cambio de prioridad -> resolución -> cierre -> reapertura (UI, como personal interno) y, como cliente, solo lo
// propio sin controles internos. También se reporta desde un envío. Contra la API real (`flask seed demo`).
// La base de la pila persiste entre corridas: cada corrida usa SKU, transportista y textos únicos. El pedido preparado
// y el envío se dejan listos por API (flujos de las Etapas 5 y 6, ya cubiertos en orders.spec.ts y shipments.spec.ts).

const API = "/api/v1";
const SUPERVISOR = { email: "supervisor@trace.local", name: "Sofía Supervisora" };

// PNG de 1x1 píxel.
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
  "base64",
);
const PDF = Buffer.from("%PDF-1.4\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n");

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

interface Incident {
  id: string;
  number: string;
  status: string;
  priority: string;
  reopened_count: number;
  customer_id: string;
  comments_count: number;
  available_actions: string[];
  evidences: { file_name: string; voided: boolean }[];
  resolutions: { cause: string; closure: unknown }[];
  related: { type: string; id: string; number: string | null } | null;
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

/** Espera la respuesta de una acción de la incidencia (la UI luego refresca o navega). */
function waitForAction(page: Page, pattern: RegExp, status = 200) {
  const promise = page.waitForResponse(
    (r) => pattern.test(new URL(r.url()).pathname) && r.request().method() === "POST",
  );
  return async () => {
    const result = await promise;
    expect(result.status(), await result.text()).toBe(status);
    return result;
  };
}

test.describe("Incidencias", () => {
  // Falla rápido si un control no aparece (en vez de esperar al límite de la prueba completa).
  test.use({ actionTimeout: 15_000 });

  test("pedido -> reporte, asignación, comentarios, evidencia, resolución, cierre y reapertura; el cliente ve lo propio", async ({
    page,
    request,
  }) => {
    test.setTimeout(300_000);
    const suffix =
      `${Date.now()}`.slice(-7) + test.info().project.name.slice(0, 1).toUpperCase();
    const sku = `E2E-INC-${suffix}`;
    const carrierCode = `EI${suffix}`;
    const title = `Faltan cajas ${suffix}`;
    const internalText = `Nota interna reservada ${suffix}`;
    const publicText = `Estamos revisando el faltante ${suffix}`;
    const customerText = `Gracias, quedo atento ${suffix}`;
    const admin = await apiToken(request, ADMIN.email);
    const supervisor = await apiToken(request, SUPERVISOR.email);
    const andinaToken = await apiToken(request, ANDINA.email);

    // ------------------------------------------------------------ pedido preparado y envío (API)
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
      name: `Producto incidencia ${suffix}`,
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
        lines: [{ product_id: product.id, expected_quantity: "4" }],
      },
    );
    await apiPost(
      request,
      admin,
      `/receipt-orders/${receiptOrder.id}/receipts`,
      { location_id: position.id, lines: [{ order_line_id: receiptOrder.lines[0].id, quantity: "4" }] },
      { "Idempotency-Key": `e2e-inc-${suffix}-${Date.now()}` },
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
      lines: [{ product_id: product.id, quantity: "4" }],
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
    const order = await apiGet<{ id: string; number: string; lines: { id: string }[] }>(
      request,
      admin,
      `/orders/${converted.order_id}`,
    );
    const carrier = await apiPost<{ id: string }>(request, admin, "/carriers", {
      code: carrierCode,
      name: `Transportista incidencias ${suffix}`,
    });
    const service = await apiPost<{ id: string }>(request, admin, `/carriers/${carrier.id}/services`, {
      code: "STD",
      name: "Estándar",
      service_type: "STANDARD",
    });
    await apiPut(request, admin, `/carriers/${carrier.id}/coverage`, {
      coverage: [{ country_code: "AR", province: "Santa Fe" }],
    });
    const shipment = await apiPost<{ id: string; number: string }>(
      request,
      admin,
      `/orders/${order.id}/shipments`,
      { carrier_id: carrier.id, carrier_service_id: service.id },
    );

    // ------------------------------------------------------------ 1) reporte desde el pedido (UI)
    await login(page, ADMIN);
    await page.goto(`/pedidos/${order.id}`);
    await page.getByRole("link", { name: "Reportar incidencia" }).click();
    await expect(page).toHaveURL(/\/incidencias\/nueva\?/);
    const form = page.getByRole("form", { name: "Nueva incidencia" });
    await expect(form).toBeVisible();
    await expect(form.getByText(order.number).first()).toBeVisible(); // operación relacionada precargada
    await form.getByLabel("Tipo de incidencia").selectOption({ label: "Faltantes" });
    await form.getByLabel("Título").fill(title);
    await form.getByLabel("Descripción").fill("Faltan 2 cajas al contar el pedido preparado.");
    await form.getByLabel("Adjuntar evidencias").setInputFiles({
      name: "conteo.png",
      mimeType: "image/png",
      buffer: PNG,
    });
    await expect(form.getByRole("list", { name: "Archivos a adjuntar" })).toContainText("conteo.png");
    const created = page.waitForResponse(
      (r) => new URL(r.url()).pathname === `${API}/incidents` && r.request().method() === "POST",
    );
    await form.getByRole("button", { name: "Reportar incidencia" }).click();
    const createdResponse = await created;
    expect(createdResponse.status(), await createdResponse.text()).toBe(201);
    const incident = (await createdResponse.json()) as Incident;
    expect(incident.status).toBe("OPEN");
    expect(incident.related).toMatchObject({ type: "ORDER", id: order.id });

    await expect(page).toHaveURL(new RegExp(`/incidencias/${incident.id}$`));
    await expect(page.getByRole("heading", { level: 1, name: incident.number })).toBeVisible();
    await expect(page.getByRole("link", { name: new RegExp(`Pedido ${order.number}`) })).toHaveAttribute(
      "href",
      `/pedidos/${order.id}`,
    );
    const evidences = page.getByRole("list", { name: "Evidencias" });
    await expect(evidences).toContainText("conteo.png"); // subida junto con el alta
    await expect(page.getByText("Sin asignar").first()).toBeVisible();

    // ------------------------------------------------------------ 2) asignación
    await page.getByRole("button", { name: "Asignar", exact: true }).click();
    const assign = page.getByRole("dialog", { name: new RegExp(`Asignar ${incident.number}`) });
    const assignee = assign.getByLabel("Responsable");
    await expect(assignee.locator("option", { hasText: SUPERVISOR.name })).toHaveCount(1);
    await assignee.selectOption({ label: SUPERVISOR.name });
    await assign.getByLabel("Comentario (opcional)").fill("Revisalo con prioridad");
    const assigned = waitForAction(page, new RegExp(`/incidents/${incident.id}/assign$`));
    await assign.getByRole("button", { name: "Asignar", exact: true }).click();
    await assigned();
    await expect(assign).toBeHidden();
    await expect(page.getByText("Asignada").first()).toBeVisible();
    await expect(page.getByText(SUPERVISOR.name).first()).toBeVisible();

    // ------------------------------------------------------------ 3) comentarios: interno y público
    const comment = page.getByRole("form", { name: "Comentar" });
    await comment.getByLabel("Nuevo comentario").fill(internalText);
    await comment.getByLabel("Comentario interno").check();
    const commentedInternal = waitForAction(page, new RegExp(`/incidents/${incident.id}/comments$`), 201);
    await comment.getByRole("button", { name: "Comentar" }).click();
    await commentedInternal();
    // El formulario se limpia al terminar la mutación: esperar a ese reinicio antes de seguir escribiendo.
    await expect(page.getByRole("list", { name: "Comentarios" })).toContainText(internalText);
    await expect(comment.getByLabel("Nuevo comentario")).toHaveValue("");
    await comment.getByLabel("Nuevo comentario").fill(publicText);
    await comment.getByLabel("Comentario interno").uncheck();
    const commentedPublic = waitForAction(page, new RegExp(`/incidents/${incident.id}/comments$`), 201);
    await comment.getByRole("button", { name: "Comentar" }).click();
    await commentedPublic();
    const comments = page.getByRole("list", { name: "Comentarios" });
    await expect(comments).toContainText(internalText);
    await expect(comments).toContainText(publicText);
    await expect(comments).toContainText("Interno");

    // ------------------------------------------------------------ 4) evidencia adicional (PDF)
    await page.getByLabel("Adjuntar evidencias").setInputFiles({
      name: "acta.pdf",
      mimeType: "application/pdf",
      buffer: PDF,
    });
    const uploaded = waitForAction(page, new RegExp(`/incidents/${incident.id}/evidences$`), 201);
    await page.getByRole("button", { name: "Subir evidencias" }).click();
    await uploaded();
    await expect(evidences).toContainText("acta.pdf");

    // ------------------------------------------------------------ 5) prioridad (evento interno)
    await page.getByRole("button", { name: "Cambiar prioridad" }).click();
    const priority = page.getByRole("dialog", { name: new RegExp(`prioridad de ${incident.number}`) });
    await priority.getByRole("combobox", { name: "Prioridad" }).selectOption({ label: "Crítica" });
    await priority.getByLabel("Motivo").fill(`Cliente estratégico ${suffix}`);
    const prioritized = waitForAction(page, new RegExp(`/incidents/${incident.id}/priority$`));
    await priority.getByRole("button", { name: "Cambiar prioridad" }).click();
    await prioritized();
    await expect(priority).toBeHidden();
    await expect(page.getByText("Crítica").first()).toBeVisible();

    // ------------------------------------------------------------ 6) iniciar resolución y resolver
    await page.getByRole("button", { name: "Iniciar resolución" }).click();
    const started = waitForAction(page, new RegExp(`/incidents/${incident.id}/transition$`));
    await page
      .getByRole("alertdialog", { name: `¿Iniciar la resolución de ${incident.number}?` })
      .getByRole("button", { name: "Confirmar" })
      .click();
    await started();
    await expect(page.getByText("En resolución").first()).toBeVisible();

    await page.getByRole("button", { name: "Resolver", exact: true }).click();
    const resolveDialog = page.getByRole("dialog", { name: `Resolver ${incident.number}` });
    await resolveDialog.getByLabel("Causa").fill("Error de conteo en la preparación");
    await resolveDialog.getByLabel("Acción correctiva").fill("Se recontó y se corrigió el registro");
    await resolveDialog.getByLabel("Resultado", { exact: true }).selectOption({ label: "Corregida" });
    await resolveDialog.getByLabel("Notas (opcional)").fill(`Nota de resolución ${suffix}`);
    const resolved = waitForAction(page, new RegExp(`/incidents/${incident.id}/resolve$`));
    await resolveDialog.getByRole("button", { name: "Resolver incidencia" }).click();
    await resolved();
    await expect(resolveDialog).toBeHidden();
    await expect(page.getByText("Resuelta").first()).toBeVisible();
    const resolutions = page.getByRole("list", { name: "Resoluciones" });
    await expect(resolutions).toContainText("Error de conteo en la preparación");
    await expect(resolutions).toContainText("Corregida");

    // ------------------------------------------------------------ 7) cierre
    await page.getByRole("button", { name: "Cerrar", exact: true }).click();
    const closeDialog = page.getByRole("dialog", { name: `¿Cerrar ${incident.number}?` });
    await closeDialog.getByLabel("Notas del cierre (opcional)").fill("Conforme");
    const closed = waitForAction(page, new RegExp(`/incidents/${incident.id}/close$`));
    await closeDialog.getByRole("button", { name: "Cerrar incidencia" }).click();
    await closed();
    await expect(page.getByText("Cerrada").first()).toBeVisible();
    // Cerrada: no admite nuevas evidencias ni más acciones que reabrir.
    await expect(page.getByLabel("Adjuntar evidencias")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Resolver", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Reabrir" })).toBeVisible();

    // ------------------------------------------------------------ 8) reapertura
    await page.getByRole("button", { name: "Reabrir" }).click();
    const reopenDialog = page.getByRole("dialog", { name: `¿Reabrir ${incident.number}?` });
    await reopenDialog.getByLabel("Motivo").fill("El cliente sigue sin recibir las cajas");
    const reopened = waitForAction(page, new RegExp(`/incidents/${incident.id}/reopen$`));
    await reopenDialog.getByRole("button", { name: "Reabrir" }).click();
    await reopened();
    await expect(page.getByText("Reabierta").first()).toBeVisible();
    const detail = await apiGet<Incident>(request, admin, `/incidents/${incident.id}`);
    expect(detail.status).toBe("REOPENED");
    expect(detail.reopened_count).toBe(1);
    expect(detail.resolutions).toHaveLength(1); // la resolución del ciclo anterior queda en el historial
    expect(detail.resolutions[0].closure).not.toBeNull();
    expect(detail.evidences.map((e) => e.file_name)).toEqual(
      expect.arrayContaining(["conteo.png", "acta.pdf"]),
    );
    await expect(page.getByRole("list", { name: "Resoluciones" })).toContainText(
      "Error de conteo en la preparación",
    );

    // ------------------------------------------------------------ 9) reporte desde un envío (UI)
    await page.goto(`/envios/${shipment.id}`);
    await page.getByRole("link", { name: "Reportar incidencia" }).click();
    await expect(page).toHaveURL(/\/incidencias\/nueva\?.*tipo=SHIPMENT/);
    const shipmentForm = page.getByRole("form", { name: "Nueva incidencia" });
    await expect(shipmentForm.getByText(shipment.number).first()).toBeVisible();
    await shipmentForm.getByLabel("Tipo de incidencia").selectOption({ label: "Demora" });
    await shipmentForm.getByLabel("Título").fill(`Envío demorado ${suffix}`);
    await shipmentForm.getByLabel("Descripción").fill("El envío no salió en el plazo comprometido.");
    const shipmentCreated = page.waitForResponse(
      (r) => new URL(r.url()).pathname === `${API}/incidents` && r.request().method() === "POST",
    );
    await shipmentForm.getByRole("button", { name: "Reportar incidencia" }).click();
    const shipmentResponse = await shipmentCreated;
    expect(shipmentResponse.status(), await shipmentResponse.text()).toBe(201);
    const shipmentIncident = (await shipmentResponse.json()) as Incident;
    expect(shipmentIncident.related).toMatchObject({ type: "SHIPMENT", id: shipment.id });
    await expect(page).toHaveURL(new RegExp(`/incidencias/${shipmentIncident.id}$`));
    await expect(page.getByRole("link", { name: new RegExp(`Envío ${shipment.number}`) })).toHaveAttribute(
      "href",
      `/envios/${shipment.id}`,
    );

    // ------------------------------------------------------------ 10) el listado interno
    await page.goto("/incidencias");
    await page.getByRole("tab", { name: "Todas" }).click();
    await page.getByLabel("Buscar incidencias").fill(suffix);
    await expect(page.getByRole("link", { name: incident.number })).toBeVisible();
    await expect(page.getByRole("link", { name: shipmentIncident.number })).toBeVisible();

    // ------------------------------------------------------------ 11) el cliente: solo lo propio, sin controles
    // El cliente reporta una incidencia propia por API (ya probado en pruebas de API) y consulta la del pedido.
    const customerIncident = await apiPost<Incident>(request, andinaToken, "/incidents", {
      type_id: (
        await apiGet<{ items: { id: string; code: string }[] }>(request, andinaToken, "/incident-types")
      ).items.find((t) => t.code === "DAMAGED_GOODS")!.id,
      title: `Dañado (cliente) ${suffix}`,
      description: "Una caja llegó rota.",
    });
    await logout(page, ADMIN);
    await login(page, ANDINA);
    await page.goto(`/incidencias/${incident.id}`);
    await expect(page.getByRole("heading", { level: 1, name: incident.number })).toBeVisible();
    await expect(page.getByText("Reabierta").first()).toBeVisible();
    const customerComments = page.getByRole("list", { name: "Comentarios" });
    await expect(customerComments).toContainText(publicText);
    await expect(page.getByText(internalText)).toHaveCount(0);
    await expect(page.getByText(`Cliente estratégico ${suffix}`)).toHaveCount(0); // motivo de prioridad (interno)
    await expect(page.getByText("Cambio de prioridad")).toHaveCount(0);
    await expect(page.getByText(`Nota de resolución ${suffix}`)).toHaveCount(0); // notas internas de la resolución
    await expect(page.getByLabel("Comentario interno")).toHaveCount(0);
    for (const name of [
      "Asignar",
      "Reasignar",
      "Pasar a análisis",
      "Iniciar resolución",
      "Resolver",
      "Cerrar",
      "Reabrir",
      "Cambiar prioridad",
      /^Anular /,
    ]) {
      await expect(page.getByRole("button", { name })).toHaveCount(0);
    }
    // Sí puede comentar (público) y adjuntar.
    await page.getByRole("form", { name: "Comentar" }).getByLabel("Nuevo comentario").fill(customerText);
    const customerCommented = waitForAction(page, new RegExp(`/incidents/${incident.id}/comments$`), 201);
    await page.getByRole("form", { name: "Comentar" }).getByRole("button", { name: "Comentar" }).click();
    await customerCommented();
    await expect(customerComments).toContainText(customerText);
    await expect(page.getByLabel("Adjuntar evidencias")).toBeVisible();

    // Listado del cliente: lo propio, sin acceso a la configuración de tipos.
    await page.goto("/incidencias");
    await page.getByRole("tab", { name: "Todas" }).click();
    await expect(page.getByRole("link", { name: incident.number })).toBeVisible();
    await expect(page.getByRole("link", { name: customerIncident.number })).toBeVisible();
    await expect(page.getByRole("link", { name: /Tipos de incidencia/ })).toHaveCount(0);
    // La API tampoco le deja operar ni ver lo interno.
    const asCustomer = await apiGet<Page_<{ id: string }>>(request, andinaToken, "/incidents?page_size=100");
    expect(asCustomer.items.map((i) => i.id)).toEqual(
      expect.arrayContaining([incident.id, customerIncident.id]),
    );
    const forbidden = await request.post(`${API}/incidents/${incident.id}/close`, {
      headers: { Authorization: `Bearer ${andinaToken}` },
      data: {},
    });
    expect(forbidden.status()).toBe(403);
    const timeline = await apiGet<{ items: { is_internal: boolean; event_type: string }[] }>(
      request,
      andinaToken,
      `/incidents/${incident.id}/timeline`,
    );
    expect(timeline.items.some((e) => e.is_internal)).toBe(false);
    expect(JSON.stringify(timeline)).not.toContain(internalText);
  });
});
