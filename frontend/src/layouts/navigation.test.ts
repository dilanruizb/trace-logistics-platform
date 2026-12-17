import { describe, expect, it } from "vitest"

import { filterNavigation, navigation } from "@/layouts/navigation"
import { PERMISSION_CODES, type PermissionCode } from "@/types/auth"

function visibleLabels(permissions: PermissionCode[]) {
  const set = new Set<string>(permissions)
  return filterNavigation(navigation, (p) => set.has(p)).flatMap((s) => s.items.map((i) => i.label))
}

describe("filterNavigation", () => {
  it("sin permisos solo deja los ítems que no declaran permiso", () => {
    expect(visibleLabels([])).toEqual(["Panel"])
  })

  it("con todos los permisos muestra todo el menú", () => {
    const all = navigation.flatMap((s) => s.items.map((i) => i.label))
    expect(visibleLabels([...PERMISSION_CODES])).toEqual(all)
  })

  it("PICKER (products.read, inventory.read, warehouses.read) no ve Usuarios ni Clientes", () => {
    const labels = visibleLabels(["products.read", "inventory.read", "warehouses.read"])
    expect(labels).toContain("Productos")
    expect(labels).toContain("Inventario")
    expect(labels).toContain("Depósitos")
    expect(labels).not.toContain("Usuarios")
    expect(labels).not.toContain("Clientes")
    expect(labels).not.toContain("Pedidos")
  })

  it("usa los permisos acordados para los módulos futuros", () => {
    const byLabel = new Map(navigation.flatMap((s) => s.items).map((i) => [i.label, i.permission]))
    expect(byLabel.get("Solicitudes")).toBe("requests.read")
    expect(byLabel.get("Pedidos")).toBe("orders.read")
    expect(byLabel.get("Preparación")).toBe("picking.read")
    expect(byLabel.get("Diferencias de picking")).toBe("picking.read")
    expect(byLabel.get("Aprobaciones")).toBe("approvals.decide")
    expect(byLabel.get("Políticas de aprobación")).toBe("approvals.manage")
    expect(byLabel.get("Depósitos")).toBe("warehouses.read")
    expect(byLabel.get("Ubicaciones")).toBe("warehouses.read")
    expect(byLabel.get("Recepciones")).toBe("receipts.read")
    expect(byLabel.get("Discrepancias")).toBe("receipts.read")
    expect(byLabel.get("Movimientos")).toBe("inventory.read")
    expect(byLabel.get("Usuarios")).toBe("users.read")
    expect(byLabel.get("Clientes")).toBe("customers.read")
  })

  it("oculta depósitos y ubicaciones a los usuarios de cliente aunque tengan el permiso", () => {
    const set = new Set<string>(["warehouses.read", "inventory.read", "receipts.read"])
    const labels = filterNavigation(navigation, (p) => set.has(p), { isExternal: true }).flatMap(
      (s) => s.items.map((i) => i.label)
    )
    expect(labels).not.toContain("Depósitos")
    expect(labels).not.toContain("Ubicaciones")
    expect(labels).toContain("Inventario")
    expect(labels).toContain("Recepciones")
  })

  it("el usuario de cliente ve solicitudes y pedidos, pero no preparación ni aprobaciones", () => {
    const set = new Set<string>([
      "requests.read",
      "orders.create",
      "orders.read",
      "picking.read",
      "approvals.decide",
      "approvals.manage",
    ])
    const labels = filterNavigation(navigation, (p) => set.has(p), { isExternal: true }).flatMap(
      (s) => s.items.map((i) => i.label)
    )
    expect(labels).toContain("Solicitudes")
    expect(labels).toContain("Pedidos")
    expect(labels).not.toContain("Preparación")
    expect(labels).not.toContain("Diferencias de picking")
    expect(labels).not.toContain("Aprobaciones")
    expect(labels).not.toContain("Políticas de aprobación")
  })

  it("los módulos de la Etapa 5 tienen ruta (ya no figuran como 'Pronto')", () => {
    const byLabel = new Map(navigation.flatMap((s) => s.items).map((i) => [i.label, i.to]))
    expect(byLabel.get("Solicitudes")).toBe("/solicitudes")
    expect(byLabel.get("Pedidos")).toBe("/pedidos")
    expect(byLabel.get("Preparación")).toBe("/preparacion")
    expect(byLabel.get("Aprobaciones")).toBe("/aprobaciones")
  })

  it("Incidencias tiene ruta y exige incidents.read", () => {
    const item = navigation.flatMap((s) => s.items).find((i) => i.label === "Incidencias")
    expect(item?.to).toBe("/incidencias")
    expect(item?.permission).toBe("incidents.read")
  })

  it("Entregas tiene ruta y exige deliveries.read", () => {
    const item = navigation.flatMap((s) => s.items).find((i) => i.label === "Entregas")
    expect(item?.to).toBe("/entregas")
    expect(item?.permission).toBe("deliveries.read")
  })

  it("elimina las secciones que quedan vacías", () => {
    const sections = filterNavigation(navigation, () => false).map((s) => s.title)
    expect(sections).not.toContain("Administración")
    expect(sections).not.toContain("Datos maestros")
  })
})
