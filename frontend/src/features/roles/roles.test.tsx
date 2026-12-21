import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { permissionModule, groupPermissions } from "@/features/roles/permission-groups"
import { roleSchema } from "@/features/roles/role-schema"
import { apiError, mockApi, type CapturedRequest } from "@/test/fetch-mock"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"
import type { PermissionItem, Role } from "@/types/roles"

const catalog: PermissionItem[] = [
  { id: 1, code: "orders.read", description: "Ver pedidos" },
  { id: 2, code: "orders.create", description: "Crear pedidos" },
  { id: 3, code: "users.read", description: "Ver usuarios" },
  { id: 4, code: "roles.read", description: "Ver roles" },
]

function makeRole(overrides: Partial<Role> = {}): Role {
  return {
    id: 1,
    name: "SUPER_ADMIN",
    description: "Acceso total",
    is_system_role: true,
    is_active: true,
    permissions: ["orders.read", "orders.create", "users.read", "roles.read"],
    ...overrides,
  }
}

const system = makeRole()
const custom = makeRole({
  id: 7,
  name: "JEFE_DEPOSITO",
  description: "Jefe de depósito",
  is_system_role: false,
  permissions: ["orders.read"],
})

const readOnlyUser = () =>
  authResponse({
    permissions: ["roles.read"],
    roles: [{ id: 2, name: "AUDITOR", customer_id: null }],
  })

describe("Roles y permisos: utilidades", () => {
  it("agrupa los permisos por módulo, ordenados", () => {
    expect(permissionModule("orders.read")).toBe("orders")
    expect(groupPermissions(catalog).map(([m, items]) => [m, items.length])).toEqual([
      ["orders", 2],
      ["roles", 1],
      ["users", 1],
    ])
  })

  it("valida el nombre con ^[A-Z][A-Z0-9_]*$", () => {
    const parse = (name: string) =>
      roleSchema.safeParse({ name, description: "", permission_codes: [] }).success
    expect(parse("JEFE_DEPOSITO")).toBe(true)
    expect(parse("A1")).toBe(true)
    expect(parse("jefe")).toBe(false)
    expect(parse("1JEFE")).toBe(false)
    expect(parse("_JEFE")).toBe(false)
    expect(parse("JEFE DEPOSITO")).toBe(false)
    expect(parse("")).toBe(false)
    expect(parse("A".repeat(51))).toBe(false)
  })
})

describe("Pantalla Roles y permisos", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("lista los roles en una tabla con tipo y cantidad de permisos", async () => {
    mockApi({ "GET /roles": [system, custom], "GET /permissions": catalog })
    renderRoute("/roles")

    await screen.findByTestId("role-row-7")
    const table = screen.getByRole("table", { name: "Roles" })
    const sysRow = within(table).getByTestId("role-row-1")
    expect(within(sysRow).getByText("SUPER_ADMIN")).toBeInTheDocument()
    expect(within(sysRow).getByText("Sistema")).toBeInTheDocument()
    expect(within(sysRow).getByText("4")).toBeInTheDocument()
    const customRow = within(table).getByTestId("role-row-7")
    expect(within(customRow).getByText("Personalizado")).toBeInTheDocument()
    expect(within(customRow).getByText("1")).toBeInTheDocument()
  })

  it("muestra los permisos agrupados por módulo", async () => {
    const user = userEvent.setup()
    mockApi({ "GET /roles": [system, custom], "GET /permissions": catalog })
    renderRoute("/roles")

    await user.click(
      await screen.findByRole("button", { name: "Editar permisos de JEFE_DEPOSITO" })
    )
    const dialog = within(await screen.findByRole("dialog", { name: /Permisos de JEFE_DEPOSITO/ }))
    const orders = (await dialog.findByText("orders", { selector: "span.capitalize" })).closest(
      "fieldset"
    )!
    expect(within(orders).getByText("1/2")).toBeInTheDocument()
    expect(within(orders).getByText("orders.create")).toBeInTheDocument()
    expect(dialog.getByText("users", { selector: "span.capitalize" })).toBeInTheDocument()
    expect(dialog.getByText("roles", { selector: "span.capitalize" })).toBeInTheDocument()
  })

  it("sin roles.manage es de solo lectura: sin botón de alta ni casillas editables", async () => {
    const user = userEvent.setup()
    mockApi({ "GET /roles": [system, custom], "GET /permissions": catalog })
    renderRoute("/roles", { session: readOnlyUser() })

    await screen.findByTestId("role-row-7")
    expect(screen.queryByTestId("role-create-button")).not.toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "Ver permisos de JEFE_DEPOSITO" }))
    const dialog = within(await screen.findByRole("dialog"))
    await dialog.findByText("orders.create")
    for (const box of dialog.getAllByRole("checkbox")) expect(box).toBeDisabled()
    expect(dialog.queryByTestId("role-permissions-save")).not.toBeInTheDocument()
    expect(dialog.getAllByRole("button", { name: "Cerrar" }).length).toBeGreaterThan(0)
  })

  it("un rol de sistema es de solo lectura aunque el usuario tenga roles.manage", async () => {
    const user = userEvent.setup()
    mockApi({ "GET /roles": [system, custom], "GET /permissions": catalog })
    renderRoute("/roles")

    await user.click(await screen.findByRole("button", { name: "Ver permisos de SUPER_ADMIN" }))
    const dialog = within(await screen.findByRole("dialog"))
    expect(await dialog.findByTestId("role-system-notice")).toBeInTheDocument()
    for (const box of dialog.getAllByRole("checkbox")) expect(box).toBeDisabled()
    expect(dialog.queryByTestId("role-permissions-save")).not.toBeInTheDocument()
  })

  it("crea un rol con permisos y envía el cuerpo esperado", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /roles": [system],
      "GET /permissions": catalog,
      "POST /roles": (request: CapturedRequest) =>
        jsonResponse(makeRole({ id: 9, is_system_role: false, ...(request.body as object) }), 201),
    })
    renderRoute("/roles")

    await user.click(await screen.findByTestId("role-create-button"))
    const dialog = within(await screen.findByRole("dialog", { name: "Nuevo rol" }))
    await user.click(await dialog.findByRole("checkbox", { name: "Todos los permisos de orders" }))
    await user.type(dialog.getByLabelText(/Nombre/), "JEFE_NUEVO")
    await user.click(dialog.getByTestId("role-create-submit"))

    await waitFor(() => expect(api.calls("POST /roles")).toHaveLength(1))
    expect(api.calls("POST /roles")[0].body).toEqual({
      name: "JEFE_NUEVO",
      description: null,
      permission_codes: ["orders.create", "orders.read"],
    })
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Nuevo rol" })).toBeNull())
  })

  it.each(["jefe", "1JEFE", "JEFE DEPOSITO"])(
    "rechaza el nombre inválido %j sin llamar a la API",
    async (name) => {
      const user = userEvent.setup()
      const api = mockApi({ "GET /roles": [system], "GET /permissions": catalog })
      renderRoute("/roles")

      await user.click(await screen.findByTestId("role-create-button"))
      const dialog = within(await screen.findByRole("dialog", { name: "Nuevo rol" }))
      await user.type(dialog.getByLabelText(/Nombre/), name)
      await user.click(dialog.getByTestId("role-create-submit"))

      expect(
        await dialog.findByText("Usá mayúsculas, números y guion bajo (ej. JEFE_DEPOSITO).")
      ).toBeInTheDocument()
      expect(api.calls("POST /roles")).toHaveLength(0)
    }
  )

  it("exige el nombre", async () => {
    const user = userEvent.setup()
    const api = mockApi({ "GET /roles": [system], "GET /permissions": catalog })
    renderRoute("/roles")

    await user.click(await screen.findByTestId("role-create-button"))
    const dialog = within(await screen.findByRole("dialog", { name: "Nuevo rol" }))
    await user.click(dialog.getByTestId("role-create-submit"))
    expect(await dialog.findByText("Ingresá el nombre del rol.")).toBeInTheDocument()
    expect(api.calls("POST /roles")).toHaveLength(0)
  })

  it("role_name_exists se muestra en español en el campo nombre", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /roles": [system],
      "GET /permissions": catalog,
      "POST /roles": () => apiError(409, "role_name_exists", "Role name already exists"),
    })
    renderRoute("/roles")

    await user.click(await screen.findByTestId("role-create-button"))
    const dialog = within(await screen.findByRole("dialog", { name: "Nuevo rol" }))
    const name = dialog.getByLabelText(/Nombre/)
    await user.type(name, "SUPER_ADMIN")
    await user.click(dialog.getByTestId("role-create-submit"))

    expect(
      await dialog.findByText("Ya existe un rol con ese nombre. Elegí otro nombre.")
    ).toBeInTheDocument()
    expect(name).toHaveAttribute("aria-invalid", "true")
  })

  it("privilege_escalation se muestra en español al crear", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /roles": [system],
      "GET /permissions": catalog,
      "POST /roles": () => apiError(403, "privilege_escalation", "Escalation"),
    })
    renderRoute("/roles")

    await user.click(await screen.findByTestId("role-create-button"))
    const dialog = within(await screen.findByRole("dialog", { name: "Nuevo rol" }))
    await user.type(dialog.getByLabelText(/Nombre/), "ROL_X")
    await user.click(dialog.getByTestId("role-create-submit"))

    expect(
      await dialog.findByText(/No podés otorgar permisos que vos no tenés/)
    ).toBeInTheDocument()
  })

  it("edita los permisos pidiendo confirmación y envía PUT con los códigos", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /roles": [system, custom],
      "GET /permissions": catalog,
      "PUT /roles/7/permissions": (request: CapturedRequest) =>
        jsonResponse(
          makeRole({
            ...custom,
            permissions: (request.body as { permission_codes: string[] }).permission_codes,
          })
        ),
    })
    renderRoute("/roles")

    await user.click(
      await screen.findByRole("button", { name: "Editar permisos de JEFE_DEPOSITO" })
    )
    const dialog = within(await screen.findByRole("dialog", { name: /Permisos de JEFE_DEPOSITO/ }))
    const save = await dialog.findByTestId("role-permissions-save")
    expect(save).toBeDisabled()
    await user.click(await dialog.findByRole("checkbox", { name: "Todos los permisos de users" }))
    expect(save).toBeEnabled()
    await user.click(save)

    const confirm = within(await screen.findByRole("alertdialog"))
    expect(confirm.getByText("¿Guardar los permisos de JEFE_DEPOSITO?")).toBeInTheDocument()
    expect(api.calls("PUT /roles/7/permissions")).toHaveLength(0)
    await user.click(confirm.getByRole("button", { name: "Guardar permisos" }))

    await waitFor(() => expect(api.calls("PUT /roles/7/permissions")).toHaveLength(1))
    expect(api.calls("PUT /roles/7/permissions")[0].body).toEqual({
      permission_codes: ["orders.read", "users.read"],
    })
  })

  it("system_role_locked al guardar se muestra en español dentro de la confirmación", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /roles": [custom],
      "GET /permissions": catalog,
      "PUT /roles/7/permissions": () => apiError(409, "system_role_locked", "Locked"),
    })
    renderRoute("/roles")

    await user.click(
      await screen.findByRole("button", { name: "Editar permisos de JEFE_DEPOSITO" })
    )
    const dialog = within(await screen.findByRole("dialog", { name: /Permisos de JEFE_DEPOSITO/ }))
    await user.click(await dialog.findByRole("checkbox", { name: "Todos los permisos de users" }))
    await user.click(dialog.getByTestId("role-permissions-save"))
    const confirm = within(await screen.findByRole("alertdialog"))
    await user.click(confirm.getByRole("button", { name: "Guardar permisos" }))

    expect(
      await confirm.findByText(
        "Este rol de sistema está protegido y sus permisos no se pueden modificar."
      )
    ).toBeInTheDocument()
  })

  it("el menú muestra «Roles y permisos» con roles.read y sin etiqueta «Pronto»", async () => {
    mockApi({ "GET /roles": [system], "GET /permissions": catalog })
    renderRoute("/roles", { session: readOnlyUser() })

    const nav = (await screen.findAllByRole("navigation", { name: "Navegación principal" }))[0]
    expect(within(nav).getByRole("link", { name: /Roles y permisos/ })).toHaveAttribute(
      "href",
      "/roles"
    )
    expect(within(nav).queryByText("Pronto")).not.toBeInTheDocument()
  })

  it("sin roles.read no hay ítem en el menú y la ruta muestra sin permisos", async () => {
    mockApi()
    const { router } = renderRoute("/roles", {
      session: authResponse({ permissions: ["orders.read"] }),
    })
    await waitFor(() => expect(screen.queryByTestId("roles-table")).toBeNull())
    expect(screen.queryByRole("link", { name: /Roles y permisos/ })).not.toBeInTheDocument()
    expect(router.state.location.pathname).toBeTruthy()
  })
})
