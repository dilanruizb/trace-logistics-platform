import {
  BadgeCheck,
  Boxes,
  Building2,
  ChartColumn,
  ClipboardList,
  LayoutDashboard,
  MapPinCheck,
  Package,
  PackageCheck,
  PackageOpen,
  TriangleAlert,
  Truck,
  Warehouse,
  type LucideIcon,
} from "lucide-react"

export interface NavItem {
  label: string
  icon: LucideIcon
  /** Ruta del módulo. Los módulos sin ruta todavía no están disponibles. */
  to?: string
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
      { label: "Clientes", icon: Building2 },
      { label: "Productos", icon: Package },
      { label: "Depósitos", icon: Warehouse },
    ],
  },
  {
    title: "Operación",
    items: [
      { label: "Recepciones", icon: PackageCheck },
      { label: "Inventario", icon: Boxes },
      { label: "Pedidos", icon: ClipboardList },
      { label: "Preparación", icon: PackageOpen },
      { label: "Despachos", icon: Truck },
      { label: "Entregas", icon: MapPinCheck },
    ],
  },
  {
    title: "Control",
    items: [
      { label: "Incidencias", icon: TriangleAlert },
      { label: "Aprobaciones", icon: BadgeCheck },
      { label: "Reportes", icon: ChartColumn },
    ],
  },
]
