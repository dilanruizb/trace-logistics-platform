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

// Etapa 10: reportes, indicadores y portal de clientes contra la pila real (requiere `flask seed demo`).
// Como administrador: catálogo (14 reportes), visor con filtros, exportación CSV (BOM, neutralización de fórmulas) y
// XLSX, e indicadores con su fórmula. Como cliente: portal con sus datos, sin reportes internos y sin datos de otro
// cliente. La base persiste entre corridas: cada corrida crea incidencias con textos únicos.

const API = "/api/v1";
const PLATA = { email: "cliente.plata@trace.local", name: "Pablo Plata" };
const INTERNAL_REPORTS = ["stock_by_customer", "operational_times"];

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

/** Crea una incidencia para un cliente (como administrador) y devuelve su número. */
async function createIncident(
  request: APIRequestContext,
  token: string,
  customerId: string,
  title: string,
): Promise<{ id: string; number: string }> {
  const types = await apiGet<{ items: { id: string; code: string }[] }>(
    request,
    token,
    "/incident-types",
  );
  const type = types.items.find((t) => t.code === "DELAY") ?? types.items[0];
  const response = await request.post(`${API}/incidents`, {
    headers: { Authorization: `Bearer ${token}` },
    data: {
      type_id: type.id,
      customer_id: customerId,
      title,
      description: "Incidencia creada por la prueba e2e de reportes",
    },
  });
  expect(
    response.ok(),
    `incidents -> ${response.status()} ${await response.text()}`,
  ).toBeTruthy();
  return (await response.json()) as { id: string; number: string };
}

async function customerIds(
  request: APIRequestContext,
  token: string,
): Promise<{ andina: string; plata: string }> {
  const page = await apiGet<{
    items: { id: string; business_name: string }[];
  }>(request, token, "/customers?page_size=100");
  const find = (name: string) => {
    const customer = page.items.find((c) => c.business_name === name);
    expect(customer, `cliente ${name}`).toBeTruthy();
    return customer!.id;
  };
  return { andina: find(ANDINA.customer), plata: find(PLATA_CUSTOMER) };
}

/** Abre el menú lateral (cajón en móvil) y devuelve la navegación visible. */
async function openNavigation(page: Page): Promise<Locator> {
  const toggle = page.getByRole("button", { name: "Abrir menú" });
  if (await toggle.isVisible()) await toggle.click();
  const nav = page
    .getByRole("navigation", { name: "Navegación principal" })
    .last();
  await expect(nav).toBeVisible();
  return nav;
}

/** Navega por el menú (cajón en móvil) al ítem indicado. */
async function goThroughMenu(page: Page, label: string) {
  const nav = await openNavigation(page);
  await nav.getByRole("link", { name: label, exact: true }).click();
}

async function readDownload(
  download: import("@playwright/test").Download,
): Promise<Buffer> {
  const stream = await download.createReadStream();
  const chunks: Buffer[] = [];
  for await (const chunk of stream) chunks.push(Buffer.from(chunk));
  return Buffer.concat(chunks);
}

test.describe("Reportes, indicadores y portal", () => {
  test.use({ actionTimeout: 15_000 });

  test("el administrador ve el catálogo, abre un reporte, filtra y exporta CSV y XLSX", async ({
    page,
    request,
  }) => {
    test.setTimeout(180_000);
    const suffix =
      `${Date.now()}`.slice(-7) +
      test.info().project.name.slice(0, 1).toUpperCase();
    const adminToken = await apiToken(request, ADMIN.email);
    const customers = await customerIds(request, adminToken);
    // Texto que una hoja de cálculo evaluaría como fórmula: el archivo debe neutralizarlo.
    const title = `=E2E-RPT-${suffix}`;
    const incident = await createIncident(
      request,
      adminToken,
      customers.andina,
      title,
    );

    // ------------------------------------------------------------ 1) catálogo desde el menú
    await login(page, ADMIN);
    await goThroughMenu(page, "Reportes");
    await expect(page).toHaveURL(/\/reportes$/);
    await expect(
      page.getByRole("heading", { level: 1, name: "Reportes" }),
    ).toBeVisible();
    const catalog = page.getByRole("list", { name: "Catálogo de reportes" });
    await expect(catalog.getByRole("listitem")).toHaveCount(14);
    for (const code of ["receipts", "incidents", ...INTERNAL_REPORTS]) {
      await expect(page.getByTestId(`report-card-${code}`)).toBeVisible();
    }
    await expect(
      page.getByTestId("report-card-stock_by_customer").getByText("Interno"),
    ).toBeVisible();

    // ------------------------------------------------------------ 2) visor: tabla, filtros
    await page.getByTestId("report-card-incidents").click();
    await expect(page).toHaveURL(/\/reportes\/incidents$/);
    await expect(
      page.getByRole("heading", { level: 1, name: "Incidencias" }),
    ).toBeVisible();
    const table = page.getByTestId("reports-table");
    await expect(
      table.getByRole("columnheader", { name: "Incidencia" }),
    ).toBeVisible();
    await expect(table.getByText(`'${title}`)).toHaveCount(0); // en pantalla se muestra tal cual
    await expect(table.getByText(title, { exact: true })).toBeVisible();
    await expect(table.getByText(incident.number)).toBeVisible();
    await expect(page.getByTestId("report-summary")).toBeVisible();

    // Filtrar por un período sin datos vacía la tabla; el filtro viaja a la API.
    const filtered = page.waitForResponse(
      (r) =>
        r.url().includes("/reports/incidents") &&
        r.url().includes("date_from=2020-01-01") &&
        r.url().includes("date_to=2020-01-31"),
    );
    await page.getByLabel("Desde").fill("2020-01-01");
    await expect(page.getByLabel("Desde")).toHaveValue("2020-01-01");
    await page.getByLabel("Hasta").fill("2020-01-31");
    expect((await filtered).status()).toBe(200);
    await expect(page.getByText("Sin resultados")).toBeVisible();
    await expect(page.getByTestId("reports-table")).toHaveCount(0);
    // Un rango invertido se avisa antes de consultar.
    await page.getByLabel("Desde").fill("2026-12-31");
    await expect(
      page.getByText("La fecha «Desde» no puede ser posterior a «Hasta»."),
    ).toBeVisible();
    await page.getByRole("button", { name: "Limpiar filtros" }).click();
    await expect(page.getByText(incident.number)).toBeVisible();

    // ------------------------------------------------------------ 3) exportación CSV
    const csvPromise = page.waitForEvent("download");
    await page.getByTestId("report-export-csv").click();
    const csv = await csvPromise;
    expect(csv.suggestedFilename()).toMatch(
      /^incidents_\d{4}-\d{2}-\d{2}\.csv$/,
    );
    const csvBytes = await readDownload(csv);
    expect([...csvBytes.subarray(0, 3)]).toEqual([0xef, 0xbb, 0xbf]); // BOM UTF-8
    const csvText = csvBytes.toString("utf-8").replace(/^\uFEFF/, "");
    expect(csvText.split("\r\n")[0]).toContain("Incidencia");
    expect(csvText).toContain(incident.number);
    expect(csvText).toContain(`'${title}`); // fórmula neutralizada con apóstrofo
    expect(csvText).not.toMatch(new RegExp(`(^|,)${title}`, "m"));

    // ------------------------------------------------------------ 4) exportación XLSX (un zip válido)
    const xlsxPromise = page.waitForEvent("download");
    await page.getByTestId("report-export-xlsx").click();
    const xlsx = await xlsxPromise;
    expect(xlsx.suggestedFilename()).toMatch(
      /^incidents_\d{4}-\d{2}-\d{2}\.xlsx$/,
    );
    const xlsxBytes = await readDownload(xlsx);
    expect(xlsxBytes.subarray(0, 2).toString("latin1")).toBe("PK"); // zip
    expect(xlsxBytes.length).toBeGreaterThan(500);

    // ------------------------------------------------------------ 5) el registro de exportaciones (auditoría)
    const audit = await apiGet<{ items: { entity_type: string }[] }>(
      request,
      adminToken,
      "/audit/events?entity_type=report_exports&page_size=5",
    );
    expect(audit.items.length).toBeGreaterThan(0);

    // ------------------------------------------------------------ 6) un reporte sin filas muestra el estado vacío
    await page.goto(
      "/reportes/failed_deliveries?desde=2020-01-01&hasta=2020-01-31",
    );
    await expect(page.getByText("Sin resultados")).toBeVisible();
  });

  test("los indicadores muestran su fórmula y «Sin datos suficientes» cuando no hay muestra", async ({
    page,
    request,
  }) => {
    test.setTimeout(120_000);
    const adminToken = await apiToken(request, ADMIN.email);
    await login(page, ADMIN);
    await goThroughMenu(page, "Indicadores");
    await expect(page).toHaveURL(/\/indicadores$/);
    await expect(
      page.getByRole("heading", { level: 1, name: "Indicadores" }),
    ).toBeVisible();
    const grid = page.getByTestId("indicators-grid");
    await expect(grid.locator("[data-testid^=indicator-card-]")).toHaveCount(8);
    for (const code of [
      "avg_receipt_time",
      "avg_picking_time",
      "avg_dispatch_time",
      "avg_delivery_time",
      "delivery_success_rate",
      "partial_delivery_rate",
      "incidents_by_period",
      "inventory_accuracy",
    ]) {
      await expect(page.getByTestId(`indicator-card-${code}`)).toBeVisible();
    }
    // La fórmula está en el detalle del cálculo.
    const card = page.getByTestId("indicator-card-delivery_success_rate");
    await card.getByText("Detalle del cálculo").click();
    await expect(card.getByText("Fórmula")).toBeVisible();
    await expect(
      card.getByText(/DELIVERED \/ \(DELIVERED \+ RETURNED\)/),
    ).toBeVisible();
    // La exactitud de inventario es un proxy y lo aclara.
    const accuracy = page.getByTestId("indicator-card-inventory_accuracy");
    await accuracy.getByText("Detalle del cálculo").click();

    // Un período sin ninguna operación: todos sin muestra (nunca ceros inventados).
    const response = page.waitForResponse(
      (r) =>
        r.url().includes("/indicators") &&
        r.url().includes("date_from=2019-01-01"),
    );
    await page.getByLabel("Desde").fill("2019-01-01");
    await page.getByLabel("Hasta").fill("2019-01-31");
    expect((await response).status()).toBe(200);
    await expect(
      grid.getByText("Sin datos suficientes", { exact: true }),
    ).toHaveCount(8);
    await expect(page.getByTestId("indicators-times-chart")).toHaveCount(0);
    // Coincide con la API: todos available=false y valor nulo.
    const items = await apiGet<{ available: boolean; value: number | null }[]>(
      request,
      adminToken,
      "/indicators?date_from=2019-01-01&date_to=2019-01-31",
    );
    expect(items).toHaveLength(8);
    expect(items.every((i) => !i.available && i.value === null)).toBe(true);
  });

  test("el cliente ve su portal y solo sus datos; no accede a reportes internos ni a datos de otro cliente", async ({
    page,
    request,
  }) => {
    test.setTimeout(240_000);
    const suffix =
      `${Date.now()}`.slice(-7) +
      test.info().project.name.slice(0, 1).toUpperCase();
    const adminToken = await apiToken(request, ADMIN.email);
    const customers = await customerIds(request, adminToken);
    const ownTitle = `E2E-RPT-ANDINA-${suffix}`;
    const foreignTitle = `E2E-RPT-PLATA-${suffix}`;
    await createIncident(request, adminToken, customers.andina, ownTitle);
    await createIncident(request, adminToken, customers.plata, foreignTitle);
    const andinaToken = await apiToken(request, ANDINA.email);

    // ------------------------------------------------------------ 1) portal propio (entrada de menú solo para clientes)
    await login(page, ANDINA);
    await goThroughMenu(page, "Portal");
    await expect(page).toHaveURL(/\/portal$/);
    await expect(
      page.getByRole("heading", { level: 1, name: "Portal de clientes" }),
    ).toBeVisible();
    // El cliente no elige cliente: el backend lo fuerza.
    await expect(page.getByLabel("Cliente del portal")).toHaveCount(0);
    const overview = page.getByTestId("portal-overview");
    await expect(overview).toBeVisible();
    for (const id of [
      "portal-stock-on-hand",
      "portal-stock-available",
      "portal-stock-reserved",
      "portal-stock-blocked",
      "portal-stock-inspection",
      "portal-open-orders",
      "portal-in-transit",
      "portal-open-incidents",
    ]) {
      await expect(page.getByTestId(id)).toBeVisible();
    }
    // Los contadores de la pantalla son los de la API del propio cliente.
    const api = await apiGet<{
      open_incidents: number;
      open_orders: number;
      shipments_in_transit: number;
    }>(request, andinaToken, "/portal/overview");
    await expect(page.getByTestId("portal-open-incidents")).toContainText(
      String(api.open_incidents),
    );
    await expect(page.getByTestId("portal-open-orders")).toContainText(
      String(api.open_orders),
    );
    await expect(page.getByTestId("portal-in-transit")).toContainText(
      String(api.shipments_in_transit),
    );
    expect(api.open_incidents).toBeGreaterThan(0); // la incidencia recién creada
    // Documentos: lo que se lista se puede descargar y pertenece al cliente.
    const documents = await apiGet<{
      items: { id: string; kind: string; file_name: string }[];
      total: number;
    }>(request, andinaToken, "/portal/documents?page_size=5");
    if (documents.total > 0) {
      await expect(page.getByTestId("portal-documents-table")).toBeVisible();
      const first = documents.items[0];
      const downloadPromise = page.waitForEvent("download");
      await page.getByTestId(`portal-download-${first.id}`).click();
      const download = await downloadPromise;
      expect(download.suggestedFilename()).toBeTruthy();
      const plataToken = await apiToken(request, PLATA.email);
      // El mismo documento es inaccesible para el otro cliente (404, sin revelar que existe).
      const foreign = await request.get(
        `${API}/portal/documents/${first.kind}/${first.id}/download`,
        { headers: { Authorization: `Bearer ${plataToken}` } },
      );
      expect(foreign.status()).toBe(404);
    } else {
      await expect(page.getByText("No hay documentos")).toBeVisible();
    }

    // ------------------------------------------------------------ 2) catálogo sin reportes internos
    await goThroughMenu(page, "Reportes");
    await expect(page).toHaveURL(/\/reportes$/);
    const catalog = page.getByRole("list", { name: "Catálogo de reportes" });
    await expect(catalog.getByRole("listitem")).toHaveCount(12);
    for (const code of INTERNAL_REPORTS) {
      await expect(page.getByTestId(`report-card-${code}`)).toHaveCount(0);
    }
    await expect(page.getByText("Interno", { exact: true })).toHaveCount(0);

    // Abrir directamente un reporte interno: la API responde 403 y la pantalla lo informa.
    await page.goto("/reportes/stock_by_customer");
    await expect(page.getByText("No se pudo cargar el reporte.")).toBeVisible();
    await expect(page.getByTestId("reports-table")).toHaveCount(0);
    const forbidden = await request.get(`${API}/reports/stock_by_customer`, {
      headers: { Authorization: `Bearer ${andinaToken}` },
    });
    expect(forbidden.status()).toBe(403);
    expect((await forbidden.json()).error.code).toBe("internal_user_required");

    // ------------------------------------------------------------ 3) solo sus datos, también en reportes
    await page.goto("/reportes/incidents");
    const table = page.getByTestId("reports-table");
    await expect(table.getByText(ownTitle)).toBeVisible();
    await expect(page.getByText(foreignTitle)).toHaveCount(0);
    await expect(table.getByText(PLATA_CUSTOMER)).toHaveCount(0);
    // Pedir otro cliente a la API es 403 (el cliente va forzado).
    const other = await request.get(
      `${API}/reports/incidents?customer_id=${customers.plata}`,
      { headers: { Authorization: `Bearer ${andinaToken}` } },
    );
    expect(other.status()).toBe(403);
    expect((await other.json()).error.code).toBe("customer_scope_violation");
    // El cliente exporta solo lo suyo.
    const downloadPromise = page.waitForEvent("download");
    await page.getByTestId("report-export-csv").click();
    const csvText = (await readDownload(await downloadPromise)).toString(
      "utf-8",
    );
    expect(csvText).toContain(ownTitle);
    expect(csvText).not.toContain(foreignTitle);
    expect(csvText).not.toContain(PLATA_CUSTOMER);

    // ------------------------------------------------------------ 4) indicadores del cliente
    await goThroughMenu(page, "Indicadores");
    await expect(page.getByTestId("indicators-grid")).toBeVisible();
    await expect(page.getByLabel("Filtrar por cliente")).toHaveCount(0);

    // ------------------------------------------------------------ 5) el otro cliente ve lo suyo y no lo de Andina
    await logout(page, ANDINA);
    await login(page, PLATA);
    await page.goto("/reportes/incidents");
    const plataTable = page.getByTestId("reports-table");
    await expect(plataTable.getByText(foreignTitle)).toBeVisible();
    await expect(page.getByText(ownTitle)).toHaveCount(0);
  });
});
