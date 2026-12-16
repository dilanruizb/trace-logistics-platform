import {
  BadgeCheck,
  Boxes,
  Building2,
  ChartColumn,
  ClipboardList,
  FolderTree,
  Hash,
  Layers,
  LayoutDashboard,
  MapPinCheck,
  Package,
  PackageCheck,
  PackageOpen,
  TriangleAlert,
  Truck,
  Warehouse,
  ScanBarcode,
  ScrollText,
  ShieldCheck,
  Users,
  type LucideIcon,
} from "lucide-react"

import type { PermissionCode } from "@/types/auth"

export interface NavItem {
  label: string
  icon: LucideIcon
  /** Ruta del módulo. Los módulos sin ruta todavía no están disponibles. */
  to?: string
  /**
   * Permiso necesario para ver el ítem. Sin permiso declarado, lo ve cualquier usuario
   * autenticado. Ocultar el ítem es solo una ayuda visual: el backend autoriza cada endpoint.
   */
  permission?: PermissionCode
}

export interface NavSection {
  title: string
  items: NavItem[]
}

export const navigation: NavSection[] = [
  {
    title: "General",
    items: [{ label: "Panel", icon: LayoutDashboard, to: "/" }],
  },
  {
    title: "Datos maestros",
    items: [
      { label: "Clientes", icon: Building2, to: "/clientes", permission: "customers.read" },
      { label: "Categorías", icon: FolderTree, to: "/categorias", permission: "products.read" },
      { label: "Productos", icon: Package, to: "/productos", permission: "products.read" },
      {
        label: "Buscar por código",
        icon: ScanBarcode,
        to: "/identificadores",
        permission: "products.read",
      },
      { label: "Lotes", icon: Layers, to: "/lotes", permission: "products.read" },
      { label: "Series", icon: Hash, to: "/series", permission: "products.read" },
      { label: "Depósitos", icon: Warehouse, permission: "inventory.read" },
    ],
  },
  {
    title: "Operación",
    items: [
      { label: "Recepciones", icon: PackageCheck, permission: "receipts.create" },
      { label: "Inventario", icon: Boxes, permission: "inventory.read" },
      { label: "Pedidos", icon: ClipboardList, permission: "orders.create" },
      { label: "Preparación", icon: PackageOpen, permission: "inventory.move" },
      { label: "Despachos", icon: Truck, permission: "shipments.read" },
      { label: "Entregas", icon: MapPinCheck, permission: "shipments.read" },
    ],
  },
  {
    title: "Control",
    items: [
      { label: "Incidencias", icon: TriangleAlert },
      { label: "Aprobaciones", icon: BadgeCheck },
      { label: "Reportes", icon: ChartColumn, permission: "reports.read" },
      { label: "Auditoría", icon: ScrollText, permission: "audit.read" },
    ],
  },
  {
    title: "Administración",
    items: [
      { label: "Usuarios", icon: Users, to: "/usuarios", permission: "users.read" },
      { label: "Roles y permisos", icon: ShieldCheck, permission: "roles.read" },
    ],
  },
]

/** Devuelve las secciones con los ítems visibles para los permisos dados (sin secciones vacías). */
export function filterNavigation(
  sections: readonly NavSection[],
  canSee: (permission: PermissionCode) => boolean
): NavSection[] {
  return sections
    .map((section) => ({
      ...section,
      items: section.items.filter((item) => !item.permission || canSee(item.permission)),
    }))
    .filter((section) => section.items.length > 0)
}
