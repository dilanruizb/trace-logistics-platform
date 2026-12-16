import { describe, expect, it } from "vitest"

import { filterNavigation, navigation } from "@/layouts/navigation"
import { PERMISSION_CODES, type PermissionCode } from "@/types/auth"

function visibleLabels(permissions: PermissionCode[]) {
  const set = new Set<string>(permissions)
  return filterNavigation(navigation, (p) => set.has(p)).flatMap((s) => s.items.map((i) => i.label))
}

describe("filterNavigation", () => {
  it("sin permisos solo deja los ítems que no declaran permiso", () => {
    expect(visibleLabels([])).toEqual(["Panel", "Incidencias", "Aprobaciones"])
  })

  it("con todos los permisos muestra todo el menú", () => {
    const all = navigation.flatMap((s) => s.items.map((i) => i.label))
    expect(visibleLabels([...PERMISSION_CODES])).toEqual(all)
  })

  it("PICKER (products.read, inventory.read) no ve Usuarios ni Clientes", () => {
    const labels = visibleLabels(["products.read", "inventory.read"])
    expect(labels).toContain("Productos")
    expect(labels).toContain("Inventario")
    expect(labels).toContain("Depósitos")
    expect(labels).not.toContain("Usuarios")
    expect(labels).not.toContain("Clientes")
    expect(labels).not.toContain("Pedidos")
  })

  it("usa los permisos acordados para los módulos futuros", () => {
    const byLabel = new Map(navigation.flatMap((s) => s.items).map((i) => [i.label, i.permission]))
    expect(byLabel.get("Pedidos")).toBe("orders.create")
    expect(byLabel.get("Preparación")).toBe("inventory.move")
    expect(byLabel.get("Depósitos")).toBe("inventory.read")
    expect(byLabel.get("Usuarios")).toBe("users.read")
    expect(byLabel.get("Clientes")).toBe("customers.read")
  })

  it("elimina las secciones que quedan vacías", () => {
    const sections = filterNavigation(navigation, () => false).map((s) => s.title)
    expect(sections).not.toContain("Administración")
    expect(sections).not.toContain("Datos maestros")
  })
})
