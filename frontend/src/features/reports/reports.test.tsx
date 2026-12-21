import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { apiError, mockApi, page } from "@/test/fetch-mock"
import { authResponse, jsonResponse, renderRoute, testUser } from "@/test/render"
import {
  CATALOG,
  INDICATORS,
  makeCatalogItem,
  makeIndicator,
  makeOverview,
  makePortalDocument,
  makeReport,
} from "@/test/report-fixtures"
import { PERMISSION_CODES } from "@/types/auth"
import type { ReportResult } from "@/types/reports"

const CUSTOMER_ID = "c0000000-0000-4000-8000-000000000001"

const OPTION_LISTS = {
  "GET /customers": page([
    { id: CUSTOMER_ID, business_name: "Andina S.A.", is_active: true },
    { id: "c-2", business_name: "Plata S.R.L.", is_active: true },
  ]),
  "GET /products": page([]),
  "GET /warehouses": page([]),
  "GET /carriers": page([]),
}

const lastQuery = (api: ReturnType<typeof mockApi>, key: string) =>
  new URLSearchParams(api.calls(key).at(-1)?.search ?? "")

const without = (...removed: string[]) =>
  authResponse({ permissions: PERMISSION_CODES.filter((code) => !removed.includes(code)) })

/** Cliente (externo): sin permisos de administración; solo lectura (y exportación) de reportes. */
const EXTERNAL = authResponse({
  user_type: "external",
  customer: { id: CUSTOMER_ID, business_name: "Andina S.A." },
  roles: [{ id: 9, name: "CUSTOMER_USER", customer_id: CUSTOMER_ID }],
  permissions: ["reports.read", "reports.export", "products.read"],
})

beforeEach(() => {
  Object.assign(URL, { createObjectURL: vi.fn(() => "blob:x"), revokeObjectURL: vi.fn() })
})

afterEach(() => {
  vi.restoreAllMocks()
})

// --------------------------------------------------------------------------- catálogo
describe("Catálogo de reportes", () => {
  it("lista los reportes con nombre, descripción y enlace al visor", async () => {
    mockApi({ "GET /reports": CATALOG })
    renderRoute("/reportes")
    const list = await screen.findByRole("list", { name: "Catálogo de reportes" })
    expect(within(list).getAllByRole("listitem")).toHaveLength(3)
    const card = within(list).getByTestId("report-card-receipts")
    expect(card).toHaveAttribute("href", "/reportes/receipts")
    expect(within(card).getByText("Recepciones")).toBeInTheDocument()
    expect(within(card).getByText("Recepciones confirmadas del período.")).toBeInTheDocument()
    // Los reportes de uso interno se distinguen; los demás no.
    expect(
      within(screen.getByTestId("report-card-stock_by_customer")).getByText("Interno")
    ).toBeInTheDocument()
    expect(within(card).queryByText("Interno")).not.toBeInTheDocument()
  })

  it("muestra el esqueleto de carga y luego el catálogo", async () => {
    mockApi({ "GET /reports": CATALOG })
    renderRoute("/reportes")
    expect(screen.getByRole("status", { name: "Cargando reportes" })).toBeInTheDocument()
    await screen.findByTestId("reports-catalog")
    expect(screen.queryByRole("status", { name: "Cargando reportes" })).not.toBeInTheDocument()
  })

  it("muestra el estado vacío cuando no hay reportes habilitados", async () => {
    mockApi({ "GET /reports": [] })
    renderRoute("/reportes")
    expect(await screen.findByText("No hay reportes disponibles")).toBeInTheDocument()
    expect(screen.queryByTestId("reports-catalog")).not.toBeInTheDocument()
  })

  it("muestra el error de la API y permite reintentar", async () => {
    let calls = 0
    mockApi({
      "GET /reports": () => {
        calls += 1
        return calls === 1
          ? apiError(500, "internal_error", "Falla interna")
          : jsonResponse(CATALOG)
      },
    })
    renderRoute("/reportes")
    const alert = await screen.findByRole("alert")
    expect(
      within(alert).getByText("No se pudo cargar el catálogo de reportes.")
    ).toBeInTheDocument()
    await userEvent.click(within(alert).getByRole("button", { name: "Reintentar" }))
    expect(await screen.findByTestId("reports-catalog")).toBeInTheDocument()
  })

  it("abre el visor al elegir un reporte", async () => {
    const api = mockApi({
      "GET /reports": CATALOG,
      "GET /reports/receipts": makeReport(),
      ...OPTION_LISTS,
    })
    renderRoute("/reportes")
    await userEvent.click(await screen.findByTestId("report-card-receipts"))
    expect(await screen.findByRole("heading", { name: "Recepciones" })).toBeInTheDocument()
    expect(await screen.findByText("RCP-000001")).toBeInTheDocument()
    expect(api.calls("GET /reports/receipts")).toHaveLength(1)
  })

  it("el usuario sin reports.read no accede al catálogo", async () => {
    const api = mockApi({ "GET /reports": CATALOG })
    renderRoute("/reportes", { session: without("reports.read") })
    expect(
      await screen.findByRole("heading", { name: /Acceso denegado|Sin permisos/i })
    ).toBeInTheDocument()
    expect(api.calls("GET /reports")).toHaveLength(0)
  })
})

// --------------------------------------------------------------------------- visor
describe("Visor de reporte: tabla, filtros y paginación", () => {
  function viewerApi(extra: Parameters<typeof mockApi>[0] = {}) {
    return mockApi({
      "GET /reports": CATALOG,
      "GET /reports/receipts": makeReport(),
      ...OPTION_LISTS,
      ...extra,
    })
  }

  it("muestra columnas, filas formateadas, resumen y fecha de generación", async () => {
    viewerApi()
    renderRoute("/reportes/receipts")
    await screen.findByText("RCP-000001")
    const table = screen.getByTestId("reports-table")
    for (const label of ["Recepción", "Recibida", "Líneas", "Cantidad recibida"]) {
      expect(within(table).getByRole("columnheader", { name: label })).toBeInTheDocument()
    }
    const rows = within(table).getAllByRole("row")
    expect(rows).toHaveLength(3) // cabecera + 2
    expect(within(rows[1]).getByText("RCP-000001")).toBeInTheDocument()
    expect(within(rows[1]).getByText("10.000")).toBeInTheDocument()
    expect(within(rows[2]).getByText("4.500")).toBeInTheDocument()
    // Las columnas numéricas se alinean a la derecha.
    expect(within(table).getByRole("columnheader", { name: "Líneas" })).toHaveClass("text-right")
    expect(within(table).getByRole("columnheader", { name: "Recepción" })).not.toHaveClass(
      "text-right"
    )
    const summary = screen.getByTestId("report-summary")
    expect(within(summary).getByText("14.500")).toBeInTheDocument()
    expect(screen.getByText(/Generado el/)).toBeInTheDocument()
  })

  it("no se rompe con el resumen real del backend (incluye conteos agrupados `by_*`)", async () => {
    // El backend devuelve, además de totales planos, diccionarios `by_status` / `by_result`.
    const summary = {
      total_rows: 2,
      received_quantity_total: "14.500",
      by_status: { RECEIVED: 1, CLOSED: 1 },
    } as unknown as ReportResult["summary"]
    viewerApi({ "GET /reports/receipts": makeReport({ summary }) })
    renderRoute("/reportes/receipts")
    expect(await screen.findByText("RCP-000001")).toBeInTheDocument()
    expect(screen.queryByText("Algo salió mal")).not.toBeInTheDocument()
    const summaryList = screen.getByTestId("report-summary")
    expect(within(summaryList).getByText("14.500")).toBeInTheDocument()
    // Cada estado figura con su conteo.
    expect(summaryList).toHaveTextContent(/RECEIVED/)
    expect(summaryList).toHaveTextContent(/CLOSED/)
  })

  it("muestra el estado vacío cuando no hay filas", async () => {
    viewerApi({ "GET /reports/receipts": makeReport({ rows: [], total: 0, summary: {} }) })
    renderRoute("/reportes/receipts")
    expect(await screen.findByText("Sin resultados")).toBeInTheDocument()
    expect(screen.queryByTestId("reports-table")).not.toBeInTheDocument()
  })

  it("traduce los filtros de la URL a parámetros de la API", async () => {
    const api = viewerApi()
    renderRoute(
      "/reportes/receipts?desde=2026-03-01&hasta=2026-03-31&situacion=RECEIVED&producto=p-1&deposito=w-1&cliente=" +
        CUSTOMER_ID +
        "&pagina=1"
    )
    await screen.findByTestId("reports-table")
    expect(Object.fromEntries(lastQuery(api, "GET /reports/receipts"))).toEqual({
      page: "1",
      page_size: "25",
      date_from: "2026-03-01",
      date_to: "2026-03-31",
      status: "RECEIVED",
      product_id: "p-1",
      warehouse_id: "w-1",
      customer_id: CUSTOMER_ID,
    })
  })

  it("filtra desde los controles y vuelve a la primera página", async () => {
    const user = userEvent.setup()
    const api = viewerApi({
      "GET /reports/receipts": makeReport({ total: 60, page_size: 25 }),
    })
    renderRoute("/reportes/receipts?pagina=2")
    await screen.findByText("RCP-000001")
    expect(lastQuery(api, "GET /reports/receipts").get("page")).toBe("2")
    await user.type(await screen.findByLabelText("Desde"), "2026-03-05")
    await screen.findByRole("option", { name: "Andina S.A." })
    await user.selectOptions(screen.getByLabelText("Filtrar por cliente"), "Andina S.A.")
    await waitFor(() => {
      const query = lastQuery(api, "GET /reports/receipts")
      expect(query.get("date_from")).toBe("2026-03-05")
      expect(query.get("customer_id")).toBe(CUSTOMER_ID)
      expect(query.get("page")).toBe("1")
    })
  })

  it("solo ofrece los filtros que el reporte admite", async () => {
    viewerApi({
      "GET /reports/shipments_in_transit": makeReport({ code: "shipments_in_transit" }),
    })
    renderRoute("/reportes/shipments_in_transit")
    await screen.findByText("RCP-000001")
    expect(await screen.findByLabelText("Desde")).toBeInTheDocument()
    expect(screen.getByLabelText("Filtrar por tipo de operación")).toBeInTheDocument()
    // Sin `status`, `product_id` ni `customer_id` en este reporte.
    expect(screen.queryByLabelText("Filtrar por estado")).not.toBeInTheDocument()
    expect(screen.queryByLabelText("Filtrar por producto")).not.toBeInTheDocument()
    expect(screen.queryByLabelText("Filtrar por cliente")).not.toBeInTheDocument()
  })

  it("informa los filtros ignorados por el backend", async () => {
    viewerApi({
      "GET /reports/receipts": makeReport({ filters_ignored: ["carrier_id", "operation_type"] }),
    })
    renderRoute("/reportes/receipts")
    expect(await screen.findByText(/Filtros no aplicables a este reporte/)).toHaveTextContent(
      "Carrier id, Operation type"
    )
  })

  it("avisa si «Desde» es posterior a «Hasta»", async () => {
    viewerApi()
    renderRoute("/reportes/receipts?desde=2026-04-01&hasta=2026-03-01")
    expect(
      await screen.findByText("La fecha «Desde» no puede ser posterior a «Hasta».")
    ).toBeInTheDocument()
  })

  it("muestra el error de rango inválido que devuelve la API", async () => {
    viewerApi({
      "GET /reports/receipts": () =>
        apiError(422, "invalid_date_range", "El rango de fechas no puede superar 366 días."),
    })
    renderRoute("/reportes/receipts?desde=2020-01-01&hasta=2026-01-01")
    const alert = await screen.findByText("No se pudo cargar el reporte.")
    expect(alert.closest("[role=alert]")).toHaveTextContent(/366 días/)
  })

  it("«Limpiar filtros» quita todos los filtros de la consulta", async () => {
    const user = userEvent.setup()
    const api = viewerApi()
    renderRoute("/reportes/receipts?desde=2026-03-01&situacion=RECEIVED")
    await screen.findByTestId("reports-table")
    await user.click(screen.getByRole("button", { name: "Limpiar filtros" }))
    await waitFor(() => {
      const query = lastQuery(api, "GET /reports/receipts")
      expect(query.has("date_from")).toBe(false)
      expect(query.has("status")).toBe(false)
    })
    expect(screen.queryByRole("button", { name: "Limpiar filtros" })).not.toBeInTheDocument()
  })

  it("pagina con el total del backend", async () => {
    const user = userEvent.setup()
    const api = viewerApi({
      "GET /reports/receipts": makeReport({ total: 60, page_size: 25 }),
    })
    renderRoute("/reportes/receipts")
    expect(await screen.findByText("Página 1 de 3")).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "Página siguiente" }))
    await waitFor(() => expect(lastQuery(api, "GET /reports/receipts").get("page")).toBe("2"))
    expect(await screen.findByText("Página 2 de 3")).toBeInTheDocument()
  })

  it("muestra el error de carga con reintento", async () => {
    let calls = 0
    viewerApi({
      "GET /reports/receipts": () => {
        calls += 1
        return calls === 1 ? apiError(500, "internal_error", "Falla") : jsonResponse(makeReport())
      },
    })
    renderRoute("/reportes/receipts")
    const alert = (await screen.findByText("No se pudo cargar el reporte.")).closest(
      "[role=alert]"
    ) as HTMLElement
    await userEvent.click(within(alert).getByRole("button", { name: "Reintentar" }))
    expect(await screen.findByText("RCP-000001")).toBeInTheDocument()
  })

  it("un usuario de cliente no puede abrir un reporte interno (403)", async () => {
    mockApi({
      "GET /reports": CATALOG.filter((item) => item.audience === "both"),
      "GET /reports/stock_by_customer": () =>
        apiError(403, "internal_user_required", "Este reporte solo está disponible."),
      ...OPTION_LISTS,
    })
    renderRoute("/reportes/stock_by_customer", { session: EXTERNAL })
    const title = await screen.findByText("No se pudo cargar el reporte.")
    expect(title.closest("[role=alert]")).toHaveTextContent(/usuarios internos/)
    expect(screen.queryByTestId("reports-table")).not.toBeInTheDocument()
  })

  it("no ofrece el filtro de cliente a un usuario de cliente y no lo envía", async () => {
    const api = mockApi({
      "GET /reports": CATALOG,
      "GET /reports/receipts": makeReport(),
      ...OPTION_LISTS,
    })
    renderRoute(`/reportes/receipts?cliente=${CUSTOMER_ID}`, { session: EXTERNAL })
    await screen.findByTestId("reports-table")
    expect(screen.queryByLabelText("Filtrar por cliente")).not.toBeInTheDocument()
    expect(lastQuery(api, "GET /reports/receipts").has("customer_id")).toBe(false)
    expect(api.calls("GET /customers")).toHaveLength(0)
  })
})

// --------------------------------------------------------------------------- exportación
describe("Visor de reporte: exportación", () => {
  const FILE = (type: string, name: string) => () =>
    new Response("contenido", {
      status: 200,
      headers: {
        "Content-Type": type,
        "Content-Disposition": `attachment; filename="${name}"`,
      },
    })

  function exportApi(extra: Parameters<typeof mockApi>[0] = {}) {
    return mockApi({
      "GET /reports": CATALOG,
      "GET /reports/receipts": makeReport(),
      ...OPTION_LISTS,
      ...extra,
    })
  }

  it("exporta CSV con los filtros vigentes y descarga con el token", async () => {
    const user = userEvent.setup()
    const api = exportApi({
      "GET /reports/receipts/export": FILE("text/csv", "receipts_2026-03-10.csv"),
    })
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})
    renderRoute("/reportes/receipts?desde=2026-03-01&hasta=2026-03-31&situacion=RECEIVED")
    await screen.findByTestId("reports-table")
    await user.click(screen.getByRole("button", { name: /Exportar CSV/ }))
    await waitFor(() => expect(click).toHaveBeenCalled())
    const call = api.calls("GET /reports/receipts/export")[0]
    expect(Object.fromEntries(new URLSearchParams(call.search))).toEqual({
      format: "csv",
      date_from: "2026-03-01",
      date_to: "2026-03-31",
      status: "RECEIVED",
    })
    expect(call.headers.get("Authorization")).toBe("Bearer test-access-token")
    expect(URL.createObjectURL).toHaveBeenCalledTimes(1)
  })

  it("exporta XLSX", async () => {
    const api = exportApi({
      "GET /reports/receipts/export": FILE(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "receipts_2026-03-10.xlsx"
      ),
    })
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})
    renderRoute("/reportes/receipts")
    await screen.findByTestId("reports-table")
    await userEvent.click(screen.getByRole("button", { name: /Exportar XLSX/ }))
    await waitFor(() => expect(click).toHaveBeenCalled())
    expect(lastQuery(api, "GET /reports/receipts/export").get("format")).toBe("xlsx")
  })

  it("sin reports.export no muestra los botones de exportación pero sí la tabla", async () => {
    exportApi()
    renderRoute("/reportes/receipts", { session: without("reports.export") })
    expect(await screen.findByTestId("reports-table")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /Exportar CSV/ })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /Exportar XLSX/ })).not.toBeInTheDocument()
    expect(screen.queryByTestId("report-export-csv")).not.toBeInTheDocument()
  })

  it("muestra el error export_too_large sin descargar nada", async () => {
    const user = userEvent.setup()
    exportApi({
      "GET /reports/receipts/export": () =>
        apiError(
          422,
          "export_too_large",
          "La exportación supera el máximo de 50000 filas. Acote los filtros.",
          { max_rows: 50000, total_rows: 60000 }
        ),
    })
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})
    renderRoute("/reportes/receipts")
    await screen.findByTestId("reports-table")
    await user.click(screen.getByRole("button", { name: /Exportar CSV/ }))
    const alert = await screen.findByText(/No se pudo exportar el reporte\./)
    expect(alert).toHaveTextContent("supera el máximo de 50000 filas")
    expect(alert).toHaveTextContent("export_too_large")
    expect(click).not.toHaveBeenCalled()
    // La tabla sigue disponible y se puede volver a intentar con otros filtros.
    expect(screen.getByTestId("reports-table")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: /Exportar CSV/ })).toBeEnabled()
  })

  it("muestra el error 403 de exportación", async () => {
    exportApi({
      "GET /reports/receipts/export": () =>
        apiError(403, "forbidden", "No tiene permiso para exportar."),
    })
    renderRoute("/reportes/receipts")
    await screen.findByTestId("reports-table")
    await userEvent.click(screen.getByRole("button", { name: /Exportar CSV/ }))
    expect(await screen.findByText(/No se pudo exportar el reporte\./)).toBeInTheDocument()
  })

  it("deshabilita la exportación mientras el reporte no cargó", async () => {
    exportApi({ "GET /reports/receipts": () => apiError(500, "internal_error", "Falla") })
    renderRoute("/reportes/receipts")
    await screen.findByText("No se pudo cargar el reporte.")
    expect(screen.getByTestId("report-export-csv")).toBeDisabled()
    expect(screen.getByTestId("report-export-xlsx")).toBeDisabled()
  })
})

// --------------------------------------------------------------------------- indicadores
describe("Indicadores", () => {
  it("muestra los valores con su unidad y «Sin datos suficientes» cuando no hay muestra", async () => {
    mockApi({ "GET /indicators": INDICATORS, ...OPTION_LISTS })
    renderRoute("/indicadores")
    const grid = await screen.findByTestId("indicators-grid")
    const picking = within(within(grid).getByTestId("indicator-card-avg_picking_time"))
    expect(picking.getByText("5")).toBeInTheDocument()
    expect(picking.getByText("h")).toBeInTheDocument()
    expect(picking.queryByText("Sin datos suficientes")).not.toBeInTheDocument()
    // available=false: nunca se muestra 0 ni un valor inventado.
    const delivery = within(within(grid).getByTestId("indicator-card-avg_delivery_time"))
    expect(delivery.getByText("Sin datos suficientes")).toBeInTheDocument()
    expect(
      delivery.getAllByText("Sin datos suficientes en el período seleccionado.").length
    ).toBeGreaterThan(0)
    // El titular nunca es un 0 (la muestra 0 solo figura en el detalle del cálculo).
    expect(delivery.queryByText("0", { selector: "p" })).not.toBeInTheDocument()
    expect(delivery.queryByText("h")).not.toBeInTheDocument()
    expect(delivery.queryByRole("img")).not.toBeInTheDocument()
  })

  it("no confunde un 0 real disponible con «sin datos»", async () => {
    mockApi({
      "GET /indicators": [
        makeIndicator({
          code: "partial_delivery_rate",
          name: "Tasa de entregas parciales",
          value: 0,
          unit: "%",
          numerator: 0,
          denominator: 1,
          sample_size: 1,
        }),
      ],
      ...OPTION_LISTS,
    })
    renderRoute("/indicadores")
    const card = within(await screen.findByTestId("indicator-card-partial_delivery_rate"))
    expect(card.queryByText("Sin datos suficientes")).not.toBeInTheDocument()
    expect(card.getByText("0", { selector: "p" })).toBeInTheDocument()
  })

  it("muestra un anillo para los porcentajes y el desglose de incidencias", async () => {
    mockApi({ "GET /indicators": INDICATORS, ...OPTION_LISTS })
    renderRoute("/indicadores")
    const rate = within(await screen.findByTestId("indicator-card-delivery_success_rate"))
    expect(rate.getByRole("img", { name: /Tasa de entregas exitosas: 75/ })).toBeInTheDocument()
    expect(rate.getByText("%")).toBeInTheDocument()
    const incidents = within(screen.getByTestId("indicator-card-incidents_by_period"))
    expect(incidents.getAllByText("Desglose por tipo").length).toBeGreaterThan(0)
    expect(incidents.getAllByText("Faltantes").length).toBeGreaterThan(0)
    expect(incidents.getAllByText("Demora").length).toBeGreaterThan(0)
  })

  it("expone la fórmula, la base y la muestra en el detalle del cálculo", async () => {
    mockApi({ "GET /indicators": INDICATORS, ...OPTION_LISTS })
    renderRoute("/indicadores")
    const card = within(await screen.findByTestId("indicator-card-avg_picking_time"))
    const details = card.getByText("Detalle del cálculo").closest("details") as HTMLElement
    expect(within(details).getByText("Fórmula")).toBeInTheDocument()
    expect(
      within(details).getByText("promedio(completado - creado) de órdenes de picking COMPLETED")
    ).toBeInTheDocument()
    expect(within(details).getByText("Numerador")).toBeInTheDocument()
    expect(within(details).getByText("Muestra")).toBeInTheDocument()
    expect(within(details).getByText(/picking_orders.created_at/)).toBeInTheDocument()
    // También la tarjeta sin datos conserva su fórmula.
    const empty = within(screen.getByTestId("indicator-card-avg_delivery_time"))
    expect(
      empty.getByText("promedio(entregado - despachado) de envíos DELIVERED")
    ).toBeInTheDocument()
  })

  it("filtra por período y cliente", async () => {
    const user = userEvent.setup()
    const api = mockApi({ "GET /indicators": INDICATORS, ...OPTION_LISTS })
    renderRoute("/indicadores")
    await screen.findByTestId("indicators-grid")
    expect(lastQuery(api, "GET /indicators").toString()).toBe("")
    await user.type(screen.getByLabelText("Desde"), "2026-03-01")
    await user.type(screen.getByLabelText("Hasta"), "2026-03-31")
    await user.selectOptions(screen.getByLabelText("Filtrar por cliente"), "Andina S.A.")
    await waitFor(() => {
      expect(Object.fromEntries(lastQuery(api, "GET /indicators"))).toEqual({
        date_from: "2026-03-01",
        date_to: "2026-03-31",
        customer_id: CUSTOMER_ID,
      })
    })
  })

  it("un usuario de cliente no ve el filtro de cliente ni lo envía", async () => {
    const api = mockApi({ "GET /indicators": INDICATORS, ...OPTION_LISTS })
    renderRoute("/indicadores", { session: EXTERNAL })
    await screen.findByTestId("indicators-grid")
    expect(screen.queryByLabelText("Filtrar por cliente")).not.toBeInTheDocument()
    expect(lastQuery(api, "GET /indicators").has("customer_id")).toBe(false)
  })

  it("muestra el error de la API (rango inválido) con reintento", async () => {
    mockApi({
      "GET /indicators": () =>
        apiError(422, "invalid_date_range", "El rango de fechas no puede superar 366 días."),
      ...OPTION_LISTS,
    })
    renderRoute("/indicadores")
    const title = await screen.findByText("No se pudieron cargar los indicadores.")
    expect(title.closest("[role=alert]")).toHaveTextContent(/366 días/)
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeInTheDocument()
  })

  it("muestra el estado vacío y el gráfico de tiempos solo con datos disponibles", async () => {
    mockApi({ "GET /indicators": [], ...OPTION_LISTS })
    const { unmount } = renderRoute("/indicadores")
    expect(await screen.findByText("No hay indicadores disponibles")).toBeInTheDocument()
    unmount()

    mockApi({ "GET /indicators": INDICATORS, ...OPTION_LISTS })
    renderRoute("/indicadores")
    const chart = await screen.findByTestId("indicators-times-chart")
    expect(within(chart).getAllByText("Tiempo promedio de preparación").length).toBeGreaterThan(0)
    // El indicador sin muestra no aparece en el gráfico.
    expect(within(chart).queryByText("Tiempo promedio de entrega")).not.toBeInTheDocument()
  })

  it("sin ningún indicador disponible no dibuja el gráfico de tiempos", async () => {
    mockApi({
      "GET /indicators": INDICATORS.map((i) => ({ ...i, value: null, available: false })),
      ...OPTION_LISTS,
    })
    renderRoute("/indicadores")
    await screen.findByTestId("indicators-grid")
    expect(screen.queryByTestId("indicators-times-chart")).not.toBeInTheDocument()
    expect(screen.getAllByText("Sin datos suficientes")).toHaveLength(INDICATORS.length)
  })
})

// --------------------------------------------------------------------------- portal
describe("Portal de clientes", () => {
  const DOC = makePortalDocument()
  const DOCS = {
    items: [
      DOC,
      makePortalDocument({
        kind: "delivery_evidence",
        id: "d0000000-0000-4000-8000-000000000002",
        file_name: "firma.png",
        content_type: "image/png",
        size_bytes: 69,
        reference: "ENV-000001",
      }),
    ],
    page: 1,
    page_size: 20,
    total: 2,
    pages: 1,
  }

  function portalApi(extra: Parameters<typeof mockApi>[0] = {}) {
    return mockApi({
      "GET /portal/overview": makeOverview(),
      "GET /portal/documents": DOCS,
      ...OPTION_LISTS,
      ...extra,
    })
  }

  it("el usuario de cliente ve su resumen y documentos sin elegir cliente", async () => {
    const api = portalApi()
    renderRoute("/portal", { session: EXTERNAL })
    const overview = await screen.findByTestId("portal-overview")
    expect(within(screen.getByTestId("portal-stock-on-hand")).getByText("30")).toBeInTheDocument()
    expect(within(screen.getByTestId("portal-stock-available")).getByText("8")).toBeInTheDocument()
    expect(within(screen.getByTestId("portal-stock-blocked")).getByText("3")).toBeInTheDocument()
    expect(
      within(screen.getByTestId("portal-stock-inspection")).getByText("13")
    ).toBeInTheDocument()
    expect(within(screen.getByTestId("portal-open-orders")).getByText("1")).toBeInTheDocument()
    expect(within(screen.getByTestId("portal-in-transit")).getByText("2")).toBeInTheDocument()
    expect(within(screen.getByTestId("portal-open-incidents")).getByText("3")).toBeInTheDocument()
    expect(within(overview).getByText(/ENV-000001/)).toBeInTheDocument()
    const table = await screen.findByTestId("portal-documents-table")
    expect(within(table).getByText("remito.pdf")).toBeInTheDocument()
    expect(within(table).getByText("Evidencia de recepción")).toBeInTheDocument()
    expect(within(table).getByText("Evidencia de entrega")).toBeInTheDocument()
    // El cliente no elige cliente: el backend lo fuerza y la consulta no lo menciona.
    expect(screen.queryByLabelText("Cliente del portal")).not.toBeInTheDocument()
    expect(lastQuery(api, "GET /portal/overview").has("customer_id")).toBe(false)
    expect(lastQuery(api, "GET /portal/documents").has("customer_id")).toBe(false)
  })

  it("muestra el resumen con las cantidades como las envía el backend (texto decimal)", async () => {
    // El backend serializa las cantidades de stock como cadenas con 3 decimales ("30.000").
    const stock = {
      on_hand: "30.000",
      available: "8.000",
      reserved: "6.000",
      blocked: "3.000",
      inspection: "13.000",
    } as unknown as ReturnType<typeof makeOverview>["stock"]
    portalApi({ "GET /portal/overview": makeOverview({ stock }) })
    renderRoute("/portal", { session: EXTERNAL })
    await screen.findByTestId("portal-overview")
    expect(within(screen.getByTestId("portal-stock-on-hand")).getByText(/^30/)).toBeInTheDocument()
    expect(within(screen.getByTestId("portal-stock-blocked")).getByText(/^3/)).toBeInTheDocument()
  })

  it("el usuario interno debe elegir un cliente antes de consultar", async () => {
    const user = userEvent.setup()
    const api = portalApi()
    renderRoute("/portal")
    expect(await screen.findByText("Elegí un cliente")).toBeInTheDocument()
    expect(api.calls("GET /portal/overview")).toHaveLength(0)
    expect(api.calls("GET /portal/documents")).toHaveLength(0)
    await screen.findByRole("option", { name: "Andina S.A." })
    await user.selectOptions(screen.getByLabelText("Cliente del portal"), "Andina S.A.")
    await screen.findByTestId("portal-overview")
    expect(lastQuery(api, "GET /portal/overview").get("customer_id")).toBe(CUSTOMER_ID)
    expect(lastQuery(api, "GET /portal/documents").get("customer_id")).toBe(CUSTOMER_ID)
  })

  it("filtra los documentos por tipo", async () => {
    const user = userEvent.setup()
    const api = portalApi()
    renderRoute("/portal", { session: EXTERNAL })
    await screen.findByTestId("portal-documents-table")
    await user.selectOptions(
      screen.getByLabelText("Filtrar por tipo de documento"),
      "Evidencia de entrega"
    )
    await waitFor(() =>
      expect(lastQuery(api, "GET /portal/documents").get("kind")).toBe("delivery_evidence")
    )
  })

  it("descarga un documento con el token y el nombre indicado por el servidor", async () => {
    const user = userEvent.setup()
    const api = portalApi({
      [`GET /portal/documents/receipt_evidence/${DOC.id}/download`]: () =>
        new Response("%PDF-", {
          status: 200,
          headers: {
            "Content-Type": "application/pdf",
            "Content-Disposition": 'attachment; filename="remito.pdf"',
          },
        }),
    })
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})
    renderRoute("/portal", { session: EXTERNAL })
    await user.click(await screen.findByRole("button", { name: "Descargar remito.pdf" }))
    await waitFor(() => expect(click).toHaveBeenCalled())
    const call = api.calls(`GET /portal/documents/receipt_evidence/${DOC.id}/download`)[0]
    expect(call.headers.get("Authorization")).toBe("Bearer test-access-token")
  })

  it("muestra el error de descarga (documento fuera de alcance: 404)", async () => {
    const user = userEvent.setup()
    portalApi({
      [`GET /portal/documents/receipt_evidence/${DOC.id}/download`]: () =>
        apiError(404, "not_found", "El documento no existe."),
    })
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})
    renderRoute("/portal", { session: EXTERNAL })
    await user.click(await screen.findByRole("button", { name: "Descargar remito.pdf" }))
    const alert = await screen.findByText(/No se pudo descargar el documento\./)
    expect(alert).toHaveTextContent("El documento no existe.")
    expect(click).not.toHaveBeenCalled()
  })

  it("muestra el estado vacío cuando no hay documentos ni entregas", async () => {
    portalApi({
      "GET /portal/overview": makeOverview({ recent_deliveries: [] }),
      "GET /portal/documents": { items: [], page: 1, page_size: 20, total: 0, pages: 1 },
    })
    renderRoute("/portal", { session: EXTERNAL })
    expect(await screen.findByText("No hay documentos")).toBeInTheDocument()
    expect(screen.getByText("Todavía no hay entregas registradas.")).toBeInTheDocument()
    expect(screen.queryByTestId("portal-documents-table")).not.toBeInTheDocument()
  })

  it("muestra los errores del resumen y de los documentos por separado", async () => {
    portalApi({
      "GET /portal/overview": () => apiError(403, "customer_scope_violation", "Sin acceso."),
      "GET /portal/documents": DOCS,
    })
    renderRoute("/portal", { session: EXTERNAL })
    expect(await screen.findByText("No se pudo cargar el resumen.")).toBeInTheDocument()
    expect(await screen.findByTestId("portal-documents-table")).toBeInTheDocument()
    expect(screen.queryByTestId("portal-overview")).not.toBeInTheDocument()
  })

  it("pagina los documentos", async () => {
    const user = userEvent.setup()
    const api = portalApi({
      "GET /portal/documents": { ...DOCS, total: 45, pages: 3 },
    })
    renderRoute("/portal", { session: EXTERNAL })
    await screen.findByTestId("portal-documents-table")
    await user.click(screen.getByRole("button", { name: "Página siguiente" }))
    await waitFor(() => expect(lastQuery(api, "GET /portal/documents").get("page")).toBe("2"))
  })

  it("el menú del usuario de cliente incluye Portal, Reportes e Indicadores", async () => {
    portalApi()
    renderRoute("/portal", { session: EXTERNAL })
    const nav = screen.getAllByRole("navigation", { name: "Navegación principal" })[0]
    expect(within(nav).getByRole("link", { name: /Portal/ })).toHaveAttribute("href", "/portal")
    expect(within(nav).getByRole("link", { name: /Reportes/ })).toHaveAttribute("href", "/reportes")
    expect(within(nav).getByRole("link", { name: /Indicadores/ })).toHaveAttribute(
      "href",
      "/indicadores"
    )
    await screen.findByTestId("portal-overview")
  })

  it("el usuario interno no ve la entrada Portal en el menú", async () => {
    mockApi({ "GET /reports": CATALOG })
    renderRoute("/reportes", { session: authResponse(testUser) })
    const nav = screen.getAllByRole("navigation", { name: "Navegación principal" })[0]
    await screen.findByTestId("reports-catalog")
    expect(within(nav).queryByRole("link", { name: /Portal/ })).not.toBeInTheDocument()
    expect(within(nav).getByRole("link", { name: /Reportes/ })).toBeInTheDocument()
  })
})

describe("Contratos de reportes", () => {
  it("makeCatalogItem produce un reporte válido para el visor", () => {
    expect(makeCatalogItem().columns.map((c) => c.key)).toEqual([
      "number",
      "received_at",
      "line_count",
      "received_quantity",
    ])
  })
})
