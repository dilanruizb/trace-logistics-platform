import { expect, test, type Locator, type Page } from "@playwright/test";

import { ADMIN, ANDINA, login } from "./support/session";

// Etapa 11: pantalla «Roles y permisos» contra la pila real (requiere `flask seed demo`).
// Como administrador: abre la pantalla desde el menú, ve los roles de sistema con sus permisos agrupados por módulo
// (solo lectura), crea un rol personalizado y edita sus permisos con confirmación. Como cliente: el ítem no está en
// el menú y /roles no muestra la pantalla.
// La API no ofrece borrado de roles (los datos maestros no se borran): cada corrida crea un rol con nombre único
// `E2E_ROL_<sufijo>` que queda en la base de desarrollo. Limpieza manual opcional:
//   docker compose exec postgres psql -U <user> -d <db> -c "DELETE FROM roles WHERE name LIKE 'E2E_ROL_%'"

async function openNavigation(page: Page): Promise<Locator> {
  const toggle = page.getByRole("button", { name: "Abrir menú" });
  if (await toggle.isVisible()) await toggle.click();
  const nav = page
    .getByRole("navigation", { name: "Navegación principal" })
    .last();
  await expect(nav).toBeVisible();
  return nav;
}

test.describe("Roles y permisos", () => {
  test.use({ actionTimeout: 15_000 });

  test("el administrador ve roles y permisos agrupados, crea un rol y edita sus permisos", async ({
    page,
  }) => {
    test.setTimeout(120_000);
    const suffix =
      `${Date.now()}`.slice(-8) +
      test.info().project.name.slice(0, 1).toUpperCase();
    const roleName = `E2E_ROL_${suffix}`;

    await login(page, ADMIN);
    const nav = await openNavigation(page);
    await nav.getByRole("link", { name: /Roles y permisos/ }).click();
    await expect(page).toHaveURL(/\/roles$/);
    await expect(
      page.getByRole("heading", { name: "Roles y permisos" }),
    ).toBeVisible();

    // Roles de sistema, con permisos agrupados por módulo y en solo lectura.
    const table = page.getByRole("table", { name: "Roles" });
    const superRow = table.getByRole("row", { name: /SUPER_ADMIN/ });
    await expect(superRow).toBeVisible();
    await expect(superRow.getByText("Sistema")).toBeVisible();
    await superRow
      .getByRole("button", { name: "Ver permisos de SUPER_ADMIN" })
      .click();
    const view = page.getByRole("dialog", { name: /Permisos de SUPER_ADMIN/ });
    await expect(view.getByTestId("role-system-notice")).toBeVisible();
    await expect(view.locator("legend", { hasText: "roles" })).toBeVisible();
    await expect(view.locator("legend", { hasText: "users" })).toBeVisible();
    await expect(view.getByText("roles.manage", { exact: true })).toBeVisible();
    for (const box of await view.getByRole("checkbox").all()) {
      await expect(box).toBeDisabled();
    }
    await expect(view.getByTestId("role-permissions-save")).toHaveCount(0);
    await page.keyboard.press("Escape");
    await expect(view).toBeHidden();

    // Alta de un rol personalizado con nombre inválido y luego válido.
    await page.getByTestId("role-create-button").click();
    const create = page.getByRole("dialog", { name: "Nuevo rol" });
    await create.getByLabel(/Nombre/).fill("rol invalido");
    await create.getByTestId("role-create-submit").click();
    await expect(
      create.getByText(
        "Usá mayúsculas, números y guion bajo (ej. JEFE_DEPOSITO).",
      ),
    ).toBeVisible();
    await create.getByLabel(/Nombre/).fill(roleName);
    await create.getByLabel(/Descripción/).fill("Rol creado por la prueba E2E");
    await create
      .getByRole("checkbox", { name: "Todos los permisos de products" })
      .check();
    const created = page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === "/api/v1/roles" &&
        r.request().method() === "POST",
    );
    await create.getByTestId("role-create-submit").click();
    expect((await created).status()).toBe(201);
    await expect(create).toBeHidden();

    const row = table.getByRole("row", { name: new RegExp(roleName) });
    await expect(row).toBeVisible();
    await expect(row.getByText("Personalizado")).toBeVisible();

    // Un nombre repetido se informa en español.
    await page.getByTestId("role-create-button").click();
    const dup = page.getByRole("dialog", { name: "Nuevo rol" });
    await dup.getByLabel(/Nombre/).fill(roleName);
    await dup.getByTestId("role-create-submit").click();
    await expect(
      dup.getByText("Ya existe un rol con ese nombre. Elegí otro nombre."),
    ).toBeVisible();
    await dup.getByRole("button", { name: "Cancelar" }).click();
    await expect(dup).toBeHidden();

    // Edición de permisos con confirmación.
    await row
      .getByRole("button", { name: `Editar permisos de ${roleName}` })
      .click();
    const edit = page.getByRole("dialog", {
      name: new RegExp(`Permisos de ${roleName}`),
    });
    const save = edit.getByTestId("role-permissions-save");
    await expect(save).toBeDisabled();
    await edit
      .getByRole("checkbox", { name: "Todos los permisos de products" })
      .uncheck();
    await edit
      .getByRole("checkbox", { name: "Todos los permisos de customers" })
      .check();
    await expect(save).toBeEnabled();
    await save.click();
    const confirm = page.getByRole("alertdialog");
    await expect(
      confirm.getByText(`¿Guardar los permisos de ${roleName}?`),
    ).toBeVisible();
    const updated = page.waitForResponse(
      (r) =>
        /\/api\/v1\/roles\/\d+\/permissions$/.test(new URL(r.url()).pathname) &&
        r.request().method() === "PUT",
    );
    await confirm.getByRole("button", { name: "Guardar permisos" }).click();
    expect((await updated).status()).toBe(200);
    await expect(edit).toBeHidden();

    // Persistido: al recargar, el rol conserva los permisos de «customers» y no los de «products».
    await page.reload();
    const rowAfter = page
      .getByRole("table", { name: "Roles" })
      .getByRole("row", { name: new RegExp(roleName) });
    await rowAfter
      .getByRole("button", { name: `Editar permisos de ${roleName}` })
      .click();
    const again = page.getByRole("dialog", {
      name: new RegExp(`Permisos de ${roleName}`),
    });
    await expect(
      again.getByRole("checkbox", { name: "Todos los permisos de customers" }),
    ).toBeChecked();
    await expect(
      again.getByRole("checkbox", { name: "Todos los permisos de products" }),
    ).not.toBeChecked();
  });

  test("un usuario cliente no ve «Roles y permisos» ni accede a /roles", async ({
    page,
  }) => {
    await login(page, ANDINA);
    const nav = await openNavigation(page);
    await expect(
      nav.getByRole("link", { name: /Roles y permisos/ }),
    ).toHaveCount(0);
    await expect(nav.getByText("Roles y permisos")).toHaveCount(0);

    // Navegación directa: la API responde 403 y la pantalla no se muestra.
    const forbidden = page
      .waitForResponse((r) => new URL(r.url()).pathname === "/api/v1/roles", {
        timeout: 5_000,
      })
      .catch(() => null);
    await page.goto("/roles");
    const response = await forbidden;
    if (response) expect(response.status()).toBe(403);
    await expect(page.getByRole("table", { name: "Roles" })).toHaveCount(0);
    await expect(page.getByTestId("role-create-button")).toHaveCount(0);
    await expect(
      page.getByText(/no ten[ée]s permisos|sin permisos|403/i).first(),
    ).toBeVisible();
  });
});
