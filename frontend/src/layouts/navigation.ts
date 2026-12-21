import {
  ArrowRightLeft,
  BadgeCheck,
  BookmarkCheck,
  Bell,
  Plug,
  ClipboardCheck,
  ClipboardPen,
  Container,
  FileWarning,
  History,
  MapPin,
  Boxes,
  Building2,
  ChartColumn,
  ClipboardList,
  FolderTree,
  Gauge,
  Hash,
  Layers,
  Waypoints,
  LayoutDashboard,
  ListChecks,
  MapPinCheck,
  Package,
  PackageCheck,
  PackageOpen,
  PackageSearch,
  PackageX,
  TriangleAlert,
  Truck,
  Warehouse,
  ScanBarcode,
  ScrollText,
  ShieldCheck,
  Store,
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
  /** Solo para usuarios internos (los usuarios de cliente no lo ven aunque tengan el permiso). */
  internalOnly?: boolean
  /** Solo para usuarios externos (portal de clientes). */
  externalOnly?: boolean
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
      {
        label: "Transportistas",
        icon: Container,
        to: "/transportistas",
        permission: "carriers.read",
        internalOnly: true,
      },
      {
        label: "Depósitos",
        icon: Warehouse,
        to: "/depositos",
        permission: "warehouses.read",
        internalOnly: true,
      },
      {
        label: "Ubicaciones",
        icon: MapPin,
        to: "/ubicaciones",
        permission: "warehouses.read",
        internalOnly: true,
      },
    ],
  },
  {
    title: "Operación",
    items: [
      {
        label: "Órdenes de recepción",
        icon: ClipboardCheck,
        to: "/ordenes-recepcion",
        permission: "receipts.read",
      },
      { label: "Recepciones", icon: PackageCheck, to: "/recepciones", permission: "receipts.read" },
      {
        label: "Discrepancias",
        icon: FileWarning,
        to: "/discrepancias",
        permission: "receipts.read",
      },
      { label: "Inventario", icon: Boxes, to: "/inventario", permission: "inventory.read" },
      { label: "Movimientos", icon: History, to: "/movimientos", permission: "inventory.read" },
      {
        label: "Transferencias",
        icon: ArrowRightLeft,
        to: "/transferencias",
        permission: "inventory.read",
      },
      { label: "Reservas", icon: BookmarkCheck, to: "/reservas", permission: "inventory.read" },
      { label: "Solicitudes", icon: ClipboardPen, to: "/solicitudes", permission: "requests.read" },
      { label: "Pedidos", icon: ClipboardList, to: "/pedidos", permission: "orders.read" },
      {
        label: "Preparación",
        icon: PackageOpen,
        to: "/preparacion",
        permission: "picking.read",
        internalOnly: true,
      },
      {
        label: "Diferencias de picking",
        icon: PackageX,
        to: "/diferencias-picking",
        permission: "picking.read",
        internalOnly: true,
      },
      { label: "Envíos", icon: PackageSearch, to: "/envios", permission: "shipments.read" },
      {
        label: "Despachos",
        icon: Truck,
        to: "/despachos",
        permission: "shipments.read",
        internalOnly: true,
      },
      { label: "Entregas", icon: MapPinCheck, to: "/entregas", permission: "deliveries.read" },
    ],
  },
  {
    title: "Control",
    items: [
      {
        label: "Incidencias",
        icon: TriangleAlert,
        to: "/incidencias",
        permission: "incidents.read",
      },
      {
        label: "Aprobaciones",
        icon: BadgeCheck,
        to: "/aprobaciones",
        permission: "approvals.decide",
        internalOnly: true,
      },
      { label: "Reportes", icon: ChartColumn, to: "/reportes", permission: "reports.read" },
      { label: "Indicadores", icon: Gauge, to: "/indicadores", permission: "reports.read" },
      {
        label: "Portal",
        icon: Store,
        to: "/portal",
        permission: "reports.read",
        externalOnly: true,
      },
      {
        label: "Auditoría",
        icon: ScrollText,
        to: "/auditoria",
        permission: "audit.read",
        internalOnly: true,
      },
      {
        label: "Notificaciones",
        icon: Bell,
        to: "/notificaciones",
        permission: "notifications.read",
      },
      {
        label: "Trazabilidad",
        icon: Waypoints,
        to: "/trazabilidad",
        permission: "traceability.read",
      },
    ],
  },
  {
    title: "Administración",
    items: [
      { label: "Usuarios", icon: Users, to: "/usuarios", permission: "users.read" },
      {
        label: "Políticas de aprobación",
        icon: ListChecks,
        to: "/politicas-aprobacion",
        permission: "approvals.manage",
        internalOnly: true,
      },
      {
        label: "Integraciones",
        icon: Plug,
        to: "/integraciones",
        permission: "integrations.manage",
        internalOnly: true,
      },
      { label: "Roles y permisos", icon: ShieldCheck, to: "/roles", permission: "roles.read" },
    ],
  },
]

/**
 * Devuelve las secciones con los ítems visibles para los permisos dados (sin secciones vacías).
 * `isExternal` oculta los ítems solo para usuarios internos.
 */
export function filterNavigation(
  sections: readonly NavSection[],
  canSee: (permission: PermissionCode) => boolean,
  { isExternal = false }: { isExternal?: boolean } = {}
): NavSection[] {
  return sections
    .map((section) => ({
      ...section,
      items: section.items.filter(
        (item) =>
          (!item.permission || canSee(item.permission)) &&
          !(isExternal && item.internalOnly) &&
          !(!isExternal && item.externalOnly)
      ),
    }))
    .filter((section) => section.items.length > 0)
}
