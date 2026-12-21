import { execFileSync } from "node:child_process";
import path from "node:path";

import {
  expect,
  test,
  type APIRequestContext,
  type Page,
} from "@playwright/test";

import { ADMIN, ANDINA, DEMO_PASSWORD, login, logout } from "./support/session";

// Etapa 11: notificaciones e integraciones contra la pila real (requiere `flask seed demo`).
// Un evento REAL (incidencia creada por la API para el cliente Andina) entra al outbox; se ejecuta una ronda real del
// despachador (`flask notifications dispatch --once` dentro del contenedor del backend) y la notificación aparece en la
// campana del cliente tras refrescar; se marca leída; el otro cliente no la recibe; las preferencias muestran que el
// correo no está configurado (según el estado real que informa el backend); /integraciones es solo para internos.
// La base persiste entre corridas: cada corrida crea incidencias con títulos únicos.

const API = "/api/v1";
const PLATA = { email: "cliente.plata@trace.local", name: "Pablo Plata" };
const REPO_ROOT =
  process.env.E2E_REPO_ROOT ?? path.resolve(__dirname, "../../..");

interface Notification {
  id: string;
  event_type: string;
  entity_id: string | null;
  read_at: string | null;
  body: string;
  customer_id: string | null;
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
  path_: string,
): Promise<T> {
  const response = await request.get(`${API}${path_}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  expect(response.ok(), `${path_} -> ${response.status()}`).toBeTruthy();
  return (await response.json()) as T;
}

/** Una ronda real del despachador del outbox (idempotente y segura con varios workers). */
function dispatchOutbox() {
  const custom = process.env.E2E_DISPATCH_COMMAND;
  const [command, args] = custom
    ? ["sh", ["-c", custom]]
    : [
        "docker",
        [
          "compose",
          "exec",
          "-T",
          "backend",
          "flask",
          "notifications",
          "dispatch",
          "--once",
        ],
      ];
  execFileSync(command, args, {
    cwd: REPO_ROOT,
    stdio: "pipe",
    timeout: 120_000,
  });
}

async function openBell(page: Page) {
  await page.getByTestId("notification-bell").click();
}

async function unreadCount(page: Page): Promise<number> {
  const badge = page.getByTestId("notification-unread-count");
  return (await badge.count()) === 0
    ? 0
    : Number((await badge.innerText()).replace("+", ""));
}

test.describe("Notificaciones e integraciones", () => {
  test.use({ actionTimeout: 15_000 });

  test("un evento real aparece en la campana del cliente tras refrescar, se marca leída y no llega al otro cliente", async ({
    page,
    request,
  }) => {
    test.setTimeout(240_000);
    const suffix =
      `${Date.now()}`.slice(-7) +
      test.info().project.name.slice(0, 1).toUpperCase();
    const admin = await apiToken(request, ADMIN.email);

    // ---------------------------------------------------- evento real: incidencia para Andina
    const customers = await apiGet<{
      items: { id: string; business_name: string }[];
    }>(request, admin, `/customers?q=${encodeURIComponent(ANDINA.customer)}`);
    const andina = customers.items.find(
      (c) => c.business_name === ANDINA.customer,
    )!;
    const types = await apiGet<{ items: { id: string; code: string }[] }>(
      request,
      admin,
      "/incident-types",
    );
    const delay = types.items.find((t) => t.code === "DELAY")!;
    const created = await request.post(`${API}/incidents`, {
      headers: { Authorization: `Bearer ${admin}` },
      data: {
        type_id: delay.id,
        customer_id: andina.id,
        title: `Demora de entrega ${suffix}`,
        description: `Incidencia creada por la prueba e2e de notificaciones ${suffix}`,
      },
    });
    expect(created.status(), await created.text()).toBe(201);
    const incident = (await created.json()) as { id: string; number: string };

    const andinaToken = await apiToken(request, ANDINA.email);
    const plataToken = await apiToken(request, PLATA.email);

    dispatchOutbox();

    const mine = await apiGet<{ items: Notification[] }>(
      request,
      andinaToken,
      "/notifications?page_size=100",
    );
    const notification = mine.items.find((n) => n.entity_id === incident.id);
    expect(notification, "la notificación del cliente").toBeTruthy();
    expect(notification!.event_type).toBe("incident.opened");
    expect(notification!.body).toBe(
      `Se abrió la incidencia ${incident.number}.`,
    );
    expect(notification!.read_at).toBeNull();
    expect(notification!.customer_id).toBe(andina.id);

    // El otro cliente no recibe nada de este evento (ni por la API ni por la interfaz).
    const theirs = await apiGet<{ items: Notification[] }>(
      request,
      plataToken,
      "/notifications?page_size=100",
    );
    expect(theirs.items.some((n) => n.entity_id === incident.id)).toBe(false);
    expect(theirs.items.some((n) => n.body.includes(incident.number))).toBe(
      false,
    );
    const foreign = await request.post(
      `${API}/notifications/${notification!.id}/read`,
      {
        headers: { Authorization: `Bearer ${plataToken}` },
      },
    );
    expect(foreign.status()).toBe(404);

    // ---------------------------------------------------- UI: la campana del cliente
    await login(page, ANDINA);
    await page.reload(); // el contador se sondea cada 60 s: se refresca para verlo ya
    await expect(page.getByTestId("notification-unread-count")).toBeVisible();
    const before = await unreadCount(page);
    expect(before).toBeGreaterThanOrEqual(1);
    await expect(
      page.getByRole("button", {
        name: new RegExp(`Notificaciones: ${before} sin leer`),
      }),
    ).toBeVisible();
    await openBell(page);
    const item = page.getByTestId(`notification-item-${notification!.id}`);
    await expect(item).toBeVisible();
    await expect(item).toHaveAttribute("data-unread", "true");
    await expect(item).toContainText("Incidencia abierta");
    await expect(item).toContainText(
      `Se abrió la incidencia ${incident.number}.`,
    );
    await expect(
      item.getByRole("link", { name: "Ver detalle" }),
    ).toHaveAttribute("href", `/incidencias/${incident.id}`);

    const marked = page.waitForResponse(
      (r) =>
        r.url().endsWith(`/notifications/${notification!.id}/read`) &&
        r.request().method() === "POST",
    );
    await item.getByRole("button", { name: "Marcar como leída" }).click();
    expect((await marked).status()).toBe(200);
    await expect(item).toHaveAttribute("data-unread", "false");
    await expect.poll(() => unreadCount(page)).toBe(before - 1);

    // Persistió en el servidor: tras refrescar sigue leída.
    await page.reload();
    await expect(page.getByTestId("notification-bell")).toBeVisible();
    await expect.poll(() => unreadCount(page)).toBe(before - 1);
    const after = await apiGet<{ items: Notification[] }>(
      request,
      andinaToken,
      "/notifications?page_size=100",
    );
    expect(
      after.items.find((n) => n.id === notification!.id)!.read_at,
    ).not.toBeNull();

    // Página completa: la notificación está en la lista y el filtro «Solo no leídas» la oculta.
    await page.goto("/notificaciones");
    await expect(page.getByTestId("notifications-page")).toBeVisible();
    await expect(
      page.getByTestId(`notification-item-${notification!.id}`),
    ).toBeVisible();
    await page.getByRole("checkbox", { name: "Solo no leídas" }).click();
    await expect(
      page.getByTestId(`notification-item-${notification!.id}`),
    ).toHaveCount(0);
    await logout(page, ANDINA);

    // ---------------------------------------------------- UI: el otro cliente no la ve
    await login(page, PLATA);
    await page.reload();
    await openBell(page);
    await expect(
      page.getByText(`Se abrió la incidencia ${incident.number}.`),
    ).toHaveCount(0);
    await logout(page, PLATA);
  });

  test("preferencias: avisa si el correo no está configurado y guarda los cambios", async ({
    page,
    request,
  }) => {
    test.setTimeout(120_000);
    const andinaToken = await apiToken(request, ANDINA.email);
    const initial = await apiGet<{
      email_available: boolean;
      items: { event_type: string; channel: string; enabled: boolean }[];
    }>(request, andinaToken, "/notification-preferences");

    await login(page, ANDINA);
    await page.goto("/notificaciones/preferencias");
    await expect(page.getByTestId("notification-preferences")).toBeVisible();
    // La advertencia refleja el estado REAL del servidor (nunca se simula que el correo funciona).
    const warning = page.getByTestId("email-not-configured");
    if (initial.email_available) await expect(warning).toHaveCount(0);
    else
      await expect(warning).toContainText(
        "El correo electrónico no está configurado",
      );

    const email = page.getByTestId("preference-incident.resolved-email");
    const wasChecked = await email.getAttribute("data-state");
    await email.click();
    const saved = page.waitForResponse(
      (r) =>
        r.url().endsWith("/notification-preferences") &&
        r.request().method() === "PUT",
    );
    await page.getByRole("button", { name: "Guardar preferencias" }).click();
    expect((await saved).status()).toBe(200);
    await expect(page.getByText("Preferencias guardadas.")).toBeVisible();

    const changed = await apiGet<{
      items: {
        event_type: string;
        channel: string;
        enabled: boolean;
        is_default: boolean;
      }[];
    }>(request, andinaToken, "/notification-preferences");
    const row = changed.items.find(
      (i) => i.event_type === "incident.resolved" && i.channel === "email",
    )!;
    expect(row.enabled).toBe(wasChecked !== "checked");
    expect(row.is_default).toBe(false);

    // Restablece el valor inicial para no dejar la preferencia cambiada entre corridas.
    await email.click();
    await page.getByRole("button", { name: "Guardar preferencias" }).click();
    await expect(page.getByText("Preferencias guardadas.")).toBeVisible();
    await logout(page, ANDINA);
  });

  test("integraciones: solo internos; el cliente es rechazado y el estado de canales es el real", async ({
    page,
    request,
  }) => {
    test.setTimeout(120_000);
    const admin = await apiToken(request, ADMIN.email);
    const andinaToken = await apiToken(request, ANDINA.email);
    const status = await apiGet<{ email: { configured: boolean } }>(
      request,
      admin,
      "/integrations/status",
    );

    // API: el cliente recibe 403 internal_user_required aunque tenga sesión.
    const denied = await request.get(`${API}/integrations/endpoints`, {
      headers: { Authorization: `Bearer ${andinaToken}` },
    });
    expect(denied.status()).toBe(403);
    expect((await denied.json()).error.code).toBe("internal_user_required");

    // UI interno: ve la sección con el estado de canales, sin pedir secretos.
    await login(page, ADMIN);
    await page.goto("/integraciones");
    await expect(page.getByTestId("integrations-page")).toBeVisible();
    const card = page.getByTestId("integration-status");
    await expect(card).toContainText(
      status.email.configured ? "SMTP configurado" : "SMTP no configurado",
    );
    await page.getByRole("button", { name: "Nuevo endpoint" }).click();
    const dialog = page.getByRole("dialog");
    await expect(
      dialog.getByLabel("Variable de entorno del secreto"),
    ).toBeVisible();
    await expect(
      dialog.getByText(/Nunca escribas el secreto aquí/),
    ).toBeVisible();
    expect(await dialog.locator('input[type="password"]').count()).toBe(0);
    await dialog.getByRole("button", { name: "Cancelar" }).click();
    if (test.info().project.name === "desktop") {
      await expect(
        page.getByRole("link", { name: "Integraciones" }),
      ).toBeVisible();
    }
    await logout(page, ADMIN);

    // UI cliente: no ve la entrada y la ruta lo manda a /403.
    await login(page, ANDINA);
    if (test.info().project.name === "desktop") {
      await expect(
        page.getByRole("link", { name: "Integraciones" }),
      ).toHaveCount(0);
    }
    await page.goto("/integraciones");
    await expect(
      page.getByRole("heading", { name: "Sin permisos" }),
    ).toBeVisible();
    await expect(page.getByTestId("integrations-page")).toHaveCount(0);
    await logout(page, ANDINA);
  });
});
