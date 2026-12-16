import { NavLink } from "react-router"

import { Badge } from "@/components/ui/badge"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { useAuth } from "@/features/auth/auth-context"
import { filterNavigation, navigation, type NavItem } from "@/layouts/navigation"
import { cn } from "@/lib/utils"

interface SidebarNavProps {
  collapsed?: boolean
  onNavigate?: () => void
}

const itemBase =
  "flex h-9 w-full items-center gap-3 rounded-md px-2.5 text-sm font-medium outline-none transition-colors focus-visible:ring-[3px] focus-visible:ring-sidebar-ring/50 [&_svg]:size-4 [&_svg]:shrink-0"

function EnabledItem({
  item,
  collapsed,
  onNavigate,
}: {
  item: NavItem
  collapsed: boolean
  onNavigate?: () => void
}) {
  const Icon = item.icon
  const link = (
    <NavLink
      to={item.to ?? "/"}
      end={item.to === "/"}
      onClick={onNavigate}
      aria-label={collapsed ? item.label : undefined}
      className={({ isActive }) =>
        cn(
          itemBase,
          collapsed && "justify-center px-0",
          isActive
            ? "bg-sidebar-accent text-sidebar-accent-foreground"
            : "text-sidebar-foreground/80 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
        )
      }
    >
      <Icon aria-hidden="true" />
      {!collapsed && <span className="truncate">{item.label}</span>}
    </NavLink>
  )

  if (!collapsed) return link

  return (
    <Tooltip>
      <TooltipTrigger asChild>{link}</TooltipTrigger>
      <TooltipContent side="right">{item.label}</TooltipContent>
    </Tooltip>
  )
}

function DisabledItem({ item, collapsed }: { item: NavItem; collapsed: boolean }) {
  const Icon = item.icon

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          role="link"
          aria-disabled="true"
          tabIndex={0}
          aria-label={`${item.label} (próximamente)`}
          className={cn(
            itemBase,
            "cursor-not-allowed text-sidebar-foreground/45",
            collapsed && "justify-center px-0"
          )}
        >
          <Icon aria-hidden="true" />
          {!collapsed && (
            <>
              <span className="truncate">{item.label}</span>
              <Badge
                variant="outline"
                className="ml-auto border-sidebar-border px-1.5 text-[10px] font-normal text-sidebar-foreground/60"
              >
                Pronto
              </Badge>
            </>
          )}
        </span>
      </TooltipTrigger>
      <TooltipContent side="right">
        {collapsed ? `${item.label} · Próximamente` : "Próximamente"}
      </TooltipContent>
    </Tooltip>
  )
}

export function SidebarNav({ collapsed = false, onNavigate }: SidebarNavProps) {
  const { hasPermission, user } = useAuth()
  const sections = filterNavigation(navigation, (permission) => hasPermission(permission), {
    isExternal: user?.user_type === "external",
  })

  return (
    <nav aria-label="Navegación principal" className="flex flex-col gap-5">
      {sections.map((section) => (
        <div key={section.title} className="flex flex-col gap-1">
          {collapsed ? (
            <div
              className="mx-auto my-1 h-px w-6 bg-sidebar-border first:hidden"
              aria-hidden="true"
            />
          ) : (
            <p className="px-2.5 pb-1 text-[11px] font-semibold tracking-wider text-sidebar-foreground/50 uppercase">
              {section.title}
            </p>
          )}
          <ul className="flex flex-col gap-0.5">
            {section.items.map((item) => (
              <li key={item.label}>
                {item.to ? (
                  <EnabledItem item={item} collapsed={collapsed} onNavigate={onNavigate} />
                ) : (
                  <DisabledItem item={item} collapsed={collapsed} />
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  )
}
