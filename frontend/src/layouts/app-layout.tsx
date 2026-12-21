import { Menu, PanelLeftClose, PanelLeftOpen } from "lucide-react"
import { useState } from "react"
import { Outlet } from "react-router"

import { Brand } from "@/components/brand"
import { ThemeToggle } from "@/components/theme-toggle"
import { Button } from "@/components/ui/button"
import { Separator } from "@/components/ui/separator"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import { NotificationBell } from "@/features/notifications/notification-bell"
import { UserMenu } from "@/features/auth/user-menu"
import { SidebarNav } from "@/layouts/sidebar-nav"
import { cn } from "@/lib/utils"

const SIDEBAR_STORAGE_KEY = "trace.sidebar.collapsed"

function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(SIDEBAR_STORAGE_KEY) === "true"
  } catch {
    return false
  }
}

export function AppLayout() {
  const [collapsed, setCollapsed] = useState(readCollapsed)
  const [mobileOpen, setMobileOpen] = useState(false)

  const toggleCollapsed = () => {
    setCollapsed((current) => {
      const next = !current
      try {
        window.localStorage.setItem(SIDEBAR_STORAGE_KEY, String(next))
      } catch {
        // Almacenamiento no disponible (modo privado): la preferencia no se persiste.
      }
      return next
    })
  }

  return (
    <div className="flex min-h-svh bg-muted/40 print:bg-white">
      {/* Barra lateral (escritorio) */}
      <aside
        data-collapsed={collapsed}
        className={cn(
          "sticky top-0 hidden h-svh shrink-0 flex-col border-r border-sidebar-border bg-sidebar text-sidebar-foreground transition-[width] duration-200 ease-in-out md:flex print:hidden",
          collapsed ? "w-16" : "w-64"
        )}
      >
        <div className={cn("flex h-14 items-center px-4", collapsed && "justify-center px-0")}>
          <Brand collapsed={collapsed} />
        </div>
        <Separator className="bg-sidebar-border" />
        <div className={cn("flex-1 overflow-y-auto py-4", collapsed ? "px-2" : "px-3")}>
          <SidebarNav collapsed={collapsed} />
        </div>
        <Separator className="bg-sidebar-border" />
        <div className={cn("p-3 text-xs text-sidebar-foreground/50", collapsed && "text-center")}>
          {collapsed ? "v1" : "TRACE · Plataforma multicliente"}
        </div>
      </aside>

      {/* Barra lateral (móvil) */}
      <Sheet open={mobileOpen} onOpenChange={setMobileOpen}>
        <SheetContent
          side="left"
          className="w-72 gap-0 bg-sidebar p-0 text-sidebar-foreground sm:max-w-72"
        >
          <SheetHeader className="h-14 justify-center px-4 py-0">
            <SheetTitle className="sr-only">Menú de navegación</SheetTitle>
            <SheetDescription className="sr-only">
              Módulos disponibles de la plataforma TRACE
            </SheetDescription>
            <Brand />
          </SheetHeader>
          <Separator className="bg-sidebar-border" />
          <div className="flex-1 overflow-y-auto px-3 py-4">
            <SidebarNav onNavigate={() => setMobileOpen(false)} />
          </div>
        </SheetContent>
      </Sheet>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b bg-background/95 px-4 backdrop-blur supports-[backdrop-filter]:bg-background/80 md:px-6 print:hidden">
          <Button
            variant="ghost"
            size="icon"
            className="md:hidden"
            onClick={() => setMobileOpen(true)}
            aria-label="Abrir menú"
          >
            <Menu />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            className="hidden md:inline-flex"
            onClick={toggleCollapsed}
            aria-label={collapsed ? "Expandir menú lateral" : "Contraer menú lateral"}
            aria-expanded={!collapsed}
          >
            {collapsed ? <PanelLeftOpen /> : <PanelLeftClose />}
          </Button>
          <Separator orientation="vertical" className="mx-1 data-[orientation=vertical]:h-5" />
          <span className="hidden truncate text-sm font-medium text-muted-foreground sm:inline">
            Plataforma de gestión y trazabilidad logística
          </span>
          <div className="ml-auto flex items-center gap-1">
            <NotificationBell />
            <ThemeToggle />
            <Separator orientation="vertical" className="mx-1 data-[orientation=vertical]:h-5" />
            <UserMenu />
          </div>
        </header>

        <main className="flex-1 px-4 py-6 md:px-6 lg:px-8">
          <div className="mx-auto w-full max-w-6xl">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  )
}
