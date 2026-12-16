import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { makeCategory, makeCustomer } from "@/test/catalog-fixtures"
import { apiError, mockApi, page, type CapturedRequest } from "@/test/fetch-mock"
import { jsonResponse, renderRoute } from "@/test/render"

const root = makeCategory({ children_count: 1 })
const child = makeCategory({
  id: "cat-2",
  parent_id: "cat-1",
  parent_name: "Bebidas",
  name: "Aguas",
  path: "Bebidas / Aguas",
  depth: 1,
})

describe("Categorías", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("muestra el error category_cycle del backend en el campo de categoría padre", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /customers": page([makeCustomer()]),
      "GET /categories": page([root, child]),
      "PATCH /categories/cat-1": () =>
        apiError(
          409,
          "category_cycle",
          "Una categoría no puede depender de sí misma ni de sus subcategorías."
        ),
    })
    renderRoute("/categorias")

    await user.click(await screen.findByRole("button", { name: "Acciones para Bebidas" }))
    await user.click(await screen.findByRole("menuitem", { name: "Editar" }))
    const dialog = within(await screen.findByRole("dialog", { name: "Editar categoría" }))

    const parent = dialog.getByLabelText("Categoría padre")
    // La propia categoría no se ofrece como padre; el resto lo valida el backend.
    await waitFor(() =>
      expect(within(parent).getByRole("option", { name: /Bebidas \/ Aguas/ })).toBeInTheDocument()
    )
    expect(within(parent).queryByRole("option", { name: "Bebidas (general)" })).toBeNull()
    await user.selectOptions(parent, "cat-2")
    await user.click(dialog.getByRole("button", { name: "Guardar cambios" }))

    expect(
      await dialog.findByText(
        "Una categoría no puede depender de sí misma ni de sus subcategorías."
      )
    ).toBeInTheDocument()
    expect(parent).toHaveAttribute("aria-invalid", "true")
    expect(api.calls("PATCH /categories/cat-1")[0].body).toEqual({ parent_id: "cat-2" })
  })

  it("crea una categoría de cliente y filtra por ámbito", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /customers": page([makeCustomer()]),
      "GET /categories": page([root]),
      "POST /categories": (request: CapturedRequest) =>
        jsonResponse(makeCategory({ id: "cat-9", ...(request.body as object) }), 201),
    })
    renderRoute("/categorias")

    await user.selectOptions(await screen.findByLabelText("Filtrar por ámbito"), "general")
    await waitFor(() =>
      expect(api.calls("GET /categories").some((r) => r.search.includes("scope=general"))).toBe(
        true
      )
    )

    await user.click(screen.getByRole("button", { name: "Nueva categoría" }))
    const dialog = within(await screen.findByRole("dialog", { name: "Nueva categoría" }))
    await user.type(dialog.getByLabelText("Nombre"), "Lácteos")
    await user.selectOptions(dialog.getByLabelText("Ámbito"), "customer")
    await user.click(dialog.getByRole("button", { name: "Crear categoría" }))
    expect(await dialog.findByText("Elegí el cliente de la categoría.")).toBeInTheDocument()

    const customer = dialog.getByLabelText("Cliente")
    await waitFor(() => expect(within(customer).getAllByRole("option")).toHaveLength(2))
    await user.selectOptions(customer, "c-1")
    await user.click(dialog.getByRole("button", { name: "Crear categoría" }))

    await waitFor(() => expect(api.calls("POST /categories")).toHaveLength(1))
    expect(api.calls("POST /categories")[0].body).toEqual({
      name: "Lácteos",
      description: null,
      parent_id: null,
      customer_id: "c-1",
    })
  })

  it("muestra el árbol de categorías", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /customers": page([]),
      "GET /categories": page([root, child]),
      "GET /categories/tree": [{ ...root, children: [{ ...child, children: [] }] }],
    })
    renderRoute("/categorias")
    await user.click(await screen.findByRole("tab", { name: "Árbol" }))

    const tree = await screen.findByRole("tree", { name: "Árbol de categorías" })
    expect(within(tree).getByRole("treeitem", { name: "Bebidas" })).toBeInTheDocument()
    expect(within(tree).getByRole("treeitem", { name: "Aguas" })).toBeInTheDocument()
    await user.click(within(tree).getByRole("button", { name: "Contraer Bebidas" }))
    expect(within(tree).queryByRole("treeitem", { name: "Aguas" })).toBeNull()
  })
})
