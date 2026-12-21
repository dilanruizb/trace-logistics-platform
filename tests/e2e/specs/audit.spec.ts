import {
  expect,
  test,
  type APIRequestContext,
  type Locator,
  type Page,
} from "@playwright/test";

import {
  ADMIN,
  ANDINA,
  DEMO_PASSWORD,
  PLATA_CUSTOMER,
  login,
  logout,
} from "./support/session";

// Etapa 9: auditoría (triggers en PostgreSQL) y trazabilidad de extremo a extremo contra la pila real
// (requiere `flask seed demo`). Como administrador: alta y edición de un producto desde la UI, el cambio aparece en
// /auditoria con su diff, verificación de integridad, línea de tiempo del pedido y del envío, y trayectoria del
// producto. Como auditora: acceso a /auditoria. Como cliente: trazabilidad de lo propio sin actores ni ubicaciones y
// sin acceso a /auditoria. La base de la pila persiste entre corridas: cada corrida usa SKU y textos únicos.

const API = "/api/v1";
const AUDITOR = { email: "auditor@trace.local", name: "Ana Auditora" };
const PLATA_USER = { email: "cliente.plata@trace.local", name: "Pablo Plata" };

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
  expect(
    response.ok(),
    `${path} -> ${response.status()} ${await response.text()}`,
  ).toBeTruthy();
  return (await response.json()) as T;
}

/** Espera la respuesta de una mutación de la UI (la pantalla luego refresca o navega). */
function waitForMutation(
  page: Page,
  pattern: RegExp,
  method: string,
  status: number,
) {
  const promise = page.waitForResponse(
    (r) =>
      pattern.test(new URL(r.url()).pathname) &&
      r.request().method() === method,
  );
  return async () => {
    const result = await promise;
    expect(result.status(), await result.text()).toBe(status);
    return result;
  };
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

test.describe("Auditoría y trazabilidad", () => {
  test.use({ actionTimeout: 15_000 });

  test("el cambio de un producto queda auditado con su diff y la integridad se verifica; línea de tiempo y trayectoria; el cliente ve lo propio sin actores", async ({
    page,
    request,
  }) => {
    test.setTimeout(300_000);
    const suffix =
      `${Date.now()}`.slice(-7) +
      test.info().project.name.slice(0, 1).toUpperCase();
    const sku = `E2E-AUD-${suffix}`;
    const originalName = `Producto auditado ${suffix}`;
    const editedName = `Producto auditado editado ${suffix}`;
    const carrierCode = `EA${suffix}`;
    const admin = await apiToken(request, ADMIN.email);
    const supervisor = await apiToken(request, "supervisor@trace.local");
    const andinaToken = await apiToken(request, ANDINA.email);

    // ------------------------------------------------------------ 1) alta y edición de un producto (UI)
    await login(page, ADMIN);
    await page.goto("/productos");
    await page.getByRole("button", { name: "Nuevo producto" }).click();
    let dialog = page.getByRole("dialog");
    await dialog
      .getByLabel("Cliente propietario")
      .selectOption({ label: ANDINA.customer });
    await dialog.getByLabel("SKU").fill(sku);
    await dialog.getByLabel("Nombre").fill(originalName);
    await dialog.getByLabel("Unidad de medida").selectOption("UNIT");
    const created = waitForMutation(
      page,
      new RegExp(`${API}/products$`),
      "POST",
      201,
    );
    await dialog.getByRole("button", { name: "Crear producto" }).click();
    const createdResponse = await created();
    const requestId = createdResponse.headers()["x-request-id"];
    const product = (await createdResponse.json()) as { id: string };
    await expect(
      page.getByRole("heading", { name: originalName }),
    ).toBeVisible();

    await page.getByRole("button", { name: "Editar" }).click();
    dialog = page.getByRole("dialog");
    await dialog.getByLabel("Nombre").fill(editedName);
    const edited = waitForMutation(
      page,
      new RegExp(`${API}/products/${product.id}$`),
      "PATCH",
      200,
    );
    await dialog.getByRole("button", { name: "Guardar cambios" }).click();
    await edited();
    await expect(page.getByRole("heading", { name: editedName })).toBeVisible();

    // ------------------------------------------------------------ 2) el cambio en /auditoria, con diff
    await page.goto(`/auditoria?entidad=products&id=${product.id}`);
    await expect(
      page.getByRole("heading", { level: 1, name: "Auditoría" }),
    ).toBeVisible();
    const table = page.getByRole("table", { name: "Eventos de auditoría" });
    await expect(table.getByText("products.updated")).toBeVisible();
    await expect(table.getByText("products.created")).toBeVisible();
    await expect(table.getByRole("row")).toHaveCount(3); // encabezado + alta + modificación

    await page
      .getByRole("button", { name: /Ver detalle del evento products\.updated/ })
      .click();
    const sheet = page.getByRole("dialog", {
      name: "Detalle del evento de auditoría",
    });
    const diff = sheet.getByRole("table", { name: "Cambios del evento" });
    await expect(diff).toBeVisible();
    await expect(
      diff.getByRole("row", {
        name: new RegExp(`name .*${originalName}.*${editedName}`),
      }),
    ).toBeVisible();
    await expect(sheet.getByText("Admin TRACE")).toBeVisible();
    await expect(
      sheet
        .getByText("127.0.0.1")
        .or(sheet.getByText(/\d+\.\d+\.\d+\.\d+/))
        .first(),
    ).toBeVisible();
    await expect(
      sheet.getByRole("link", { name: "Ver registro" }),
    ).toHaveAttribute("href", `/productos/${product.id}`);
    // cadena de hash visible y verificación de la entidad
    await expect(
      sheet.getByRole("region", { name: "Cadena de hash" }),
    ).toBeVisible();
    const verified = page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === `${API}/audit/integrity` &&
        r.request().method() === "GET",
    );
    await sheet
      .getByRole("button", { name: "Verificar integridad de la entidad" })
      .click();
    const verifiedResponse = await verified;
    expect(verifiedResponse.status()).toBe(200);
    expect(await verifiedResponse.json()).toMatchObject({
      checked: 2,
      ok: true,
      first_broken: null,
    });
    await expect(sheet.getByText("Integridad verificada")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(sheet).toBeHidden();

    // el alta se encuentra por la solicitud HTTP que la originó
    await page.goto(`/auditoria?solicitud=${requestId}`);
    await expect(
      page
        .getByRole("table", { name: "Eventos de auditoría" })
        .getByText("products.created"),
    ).toBeVisible();

    // ------------------------------------------------------------ 3) pedido preparado + envío (API)
    const customers = await apiGet<
      Page_<{ id: string; business_name: string }>
    >(request, admin, `/customers?q=${encodeURIComponent(ANDINA.customer)}`);
    const andina = customers.items.find(
      (c) => c.business_name === ANDINA.customer,
    )!;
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
        l.location_type === "POSITION" &&
        l.is_active &&
        !l.inbound_blocked &&
        !l.outbound_blocked,
    )!;
    const staging = locations.items.find(
      (l) =>
        l.special_purpose === "DISPATCH" && l.is_active && !l.inbound_blocked,
    )!;
    expect(
      position && staging,
      "seed demo: posición y DESPACHO en DEP-CENTRAL",
    ).toBeTruthy();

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
      {
        location_id: position.id,
        lines: [{ order_line_id: receiptOrder.lines[0].id, quantity: "4" }],
      },
      { "Idempotency-Key": `e2e-aud-${suffix}-${Date.now()}` },
    );
    const solicitud = await apiPost<{ id: string }>(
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
        lines: [{ product_id: product.id, quantity: "4" }],
      },
    );
    const submitted = await apiPost<{ required_approvals: number }>(
      request,
      andinaToken,
      `/requests/${solicitud.id}/submit`,
      {},
    );
    for (const token of [supervisor, admin].slice(
      0,
      submitted.required_approvals,
    )) {
      await apiPost(request, token, `/requests/${solicitud.id}/approve`, {
        notes: "OK e2e",
      });
    }
    const converted = await apiGet<{ status: string; order_id: string }>(
      request,
      admin,
      `/requests/${solicitud.id}`,
    );
    expect(converted.status).toBe("CONVERTED");
    const picking = await apiPost<{
      id: string;
      lines: { id: string; quantity_to_pick: string }[];
    }>(request, admin, `/orders/${converted.order_id}/picking-orders`, {
      staging_location_id: staging.id,
    });
    await apiPost(request, admin, `/picking-orders/${picking.id}/start`, {});
    for (const line of picking.lines) {
      await apiPost(
        request,
        admin,
        `/picking-orders/${picking.id}/lines/${line.id}/confirm`,
        {
          picked_quantity: line.quantity_to_pick,
        },
      );
    }
    await apiPost(request, admin, `/picking-orders/${picking.id}/complete`, {});
    const order = await apiGet<{
      id: string;
      number: string;
      lines: { id: string }[];
    }>(request, admin, `/orders/${converted.order_id}`);
    const carrier = await apiPost<{ id: string }>(request, admin, "/carriers", {
      code: carrierCode,
      name: `Transportista auditoría ${suffix}`,
    });
    const service = await apiPost<{ id: string }>(
      request,
      admin,
      `/carriers/${carrier.id}/services`,
      {
        code: "STD",
        name: "Estándar",
        service_type: "STANDARD",
      },
    );
    await apiPut(request, admin, `/carriers/${carrier.id}/coverage`, {
      coverage: [{ country_code: "AR", province: "Santa Fe" }],
    });
    const shipment = await apiPost<{ id: string; number: string }>(
      request,
      admin,
      `/orders/${order.id}/shipments`,
      { carrier_id: carrier.id, carrier_service_id: service.id },
    );

    // ------------------------------------------------------------ 4) línea de tiempo del pedido y del envío (UI, interno)
    await page.goto(`/pedidos/${order.id}`);
    await page.getByRole("link", { name: "Línea de tiempo" }).click();
    await expect(page).toHaveURL(
      new RegExp(`/trazabilidad/pedido/${order.id}$`),
    );
    const orderTimeline = page.getByRole("list", {
      name: "Línea de tiempo del pedido",
    });
    await expect(orderTimeline).toBeVisible();
    for (const text of [
      "Pedido creado",
      "Preparación completada",
      `Envío creado (${shipment.number})`,
      "Admin TRACE",
    ]) {
      await expect(orderTimeline).toContainText(text);
    }
    // del origen al fin: la solicitud va antes que el envío
    const orderText = (await orderTimeline.textContent()) ?? "";
    expect(orderText.indexOf("Solicitud")).toBeGreaterThanOrEqual(0);
    expect(orderText.indexOf("Solicitud")).toBeLessThan(
      orderText.indexOf("Envío creado"),
    );
    await orderTimeline
      .getByRole("link", { name: new RegExp(shipment.number) })
      .first()
      .click();
    await expect(page).toHaveURL(new RegExp(`/envios/${shipment.id}$`));
    await page.getByRole("link", { name: "Línea de tiempo" }).click();
    await expect(page).toHaveURL(
      new RegExp(`/trazabilidad/envio/${shipment.id}$`),
    );
    await expect(
      page.getByRole("list", { name: "Línea de tiempo del envío" }),
    ).toContainText(`Envío ${shipment.number} creado`);

    // ------------------------------------------------------------ 5) trayectoria del producto (UI, interno)
    await page.goto(`/productos/${product.id}`);
    await page.getByRole("link", { name: "Trayectoria" }).click();
    await expect(page).toHaveURL(
      new RegExp(`/trazabilidad/productos/${product.id}$`),
    );
    await expect(
      page.getByRole("heading", { name: "Trayectoria: producto" }),
    ).toBeVisible();
    await expect(page.getByRole("list", { name: "Trayectoria" })).toContainText(
      "Recibido en la recepción",
    );
    await expect(
      page.getByRole("table", { name: "Existencia por ubicación" }),
    ).toBeVisible(); // solo interno
    const filtered = page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname ===
          `${API}/traceability/products/${product.id}` &&
        new URL(r.url()).searchParams.get("kind") === "MOVEMENT",
    );
    await page
      .getByLabel("Filtrar por tipo de evento")
      .selectOption({ label: "Movimientos" });
    expect((await filtered).status()).toBe(200);
    await expect(page.getByRole("list", { name: "Trayectoria" })).toContainText(
      "Ingreso por recepción",
    );
    await expect(
      page.getByRole("list", { name: "Trayectoria" }),
    ).not.toContainText("Recibido en la recepción");

    // buscador: por SKU y por número de pedido
    await page.goto("/trazabilidad");
    await page.getByRole("searchbox").fill(sku);
    const results = page.getByRole("list", { name: "Resultados" });
    await expect(results.getByRole("link", { name: editedName })).toBeVisible();
    await page.getByRole("searchbox").fill(order.number);
    await expect(
      results.getByRole("link", { name: new RegExp(order.number) }),
    ).toHaveAttribute("href", `/trazabilidad/pedido/${order.id}`);

    await logout(page, ADMIN);

    // ------------------------------------------------------------ 6) auditora: acceso de solo lectura
    await login(page, AUDITOR);
    await page.goto(`/auditoria?entidad=products&id=${product.id}`);
    await expect(
      page
        .getByRole("table", { name: "Eventos de auditoría" })
        .getByText("products.updated"),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Nuevo producto" }),
    ).toHaveCount(0);
    const globalCheck = page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === `${API}/audit/integrity` &&
        r.request().method() === "GET",
    );
    await page
      .getByRole("button", { name: "Verificar integridad de la entidad" })
      .click();
    expect((await globalCheck).status()).toBe(200);
    await expect(page.getByText("Integridad verificada")).toBeVisible();
    await logout(page, AUDITOR);

    // ------------------------------------------------------------ 7) cliente: trazabilidad propia, sin actores ni acceso a auditoría
    await login(page, ANDINA);
    const customerNav = await openNavigation(page);
    await expect(
      customerNav.getByRole("link", { name: /Trazabilidad/ }),
    ).toBeVisible();
    await expect(
      customerNav.getByRole("link", { name: /Auditoría/ }),
    ).toHaveCount(0);
    await page.goto("/auditoria");
    await expect(
      page.getByRole("heading", { name: "Sin permisos" }),
    ).toBeVisible();
    const customerToken = await apiToken(request, ANDINA.email);
    const blocked = await request.get(`${API}/audit/events`, {
      headers: { Authorization: `Bearer ${customerToken}` },
    });
    expect(blocked.status()).toBe(403);
    expect((await blocked.json()).error.code).toBe("internal_user_required");

    await page.goto(`/trazabilidad/pedido/${order.id}`);
    const customerTimeline = page.getByRole("list", {
      name: "Línea de tiempo del pedido",
    });
    await expect(customerTimeline).toContainText("Pedido creado");
    await expect(customerTimeline).toContainText(
      `Envío creado (${shipment.number})`,
    );
    await expect(customerTimeline).not.toContainText("Admin TRACE");
    await expect(customerTimeline).not.toContainText("Sofía Supervisora");
    await expect(customerTimeline).not.toContainText("DEP-CENTRAL/"); // sin códigos de ubicación

    await page.goto(`/trazabilidad/productos/${product.id}`);
    await expect(page.getByRole("list", { name: "Trayectoria" })).toContainText(
      "Recibido en la recepción",
    );
    await expect(
      page.getByRole("table", { name: "Existencia por ubicación" }),
    ).toHaveCount(0);
    await expect(
      page.getByRole("list", { name: "Trayectoria" }),
    ).not.toContainText("Admin TRACE");
    await logout(page, ANDINA);

    // ------------------------------------------------------------ 8) otro cliente (Plata): no ve lo de Andina
    await login(page, PLATA_USER);
    await page.goto(`/trazabilidad/pedido/${order.id}`);
    await expect(
      page.getByText("No se pudo cargar la línea de tiempo."),
    ).toBeVisible();
    await expect(page.getByText(order.number)).toHaveCount(0);
    await page.goto(`/trazabilidad/productos/${product.id}`);
    await expect(
      page.getByText("No se pudo cargar la trayectoria."),
    ).toBeVisible();
    await page.goto("/trazabilidad");
    await page.getByRole("searchbox").fill(sku);
    await expect(
      page.getByText(`No se encontró nada para «${sku}».`),
    ).toBeVisible();
    expect(PLATA_CUSTOMER).toBeTruthy();
  });
});
