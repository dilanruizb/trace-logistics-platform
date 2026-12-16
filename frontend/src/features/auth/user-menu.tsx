import { Building2, ChevronsUpDown, LoaderCircle, LogOut, ShieldCheck } from "lucide-react"
import { useState } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { useAuth } from "@/features/auth/auth-context"
import { initials } from "@/lib/format"
import { roleLabel } from "@/lib/roles"
import { userContextLabel } from "@/features/auth/user-labels"
import type { Me } from "@/types/auth"

function Avatar({ user }: { user: Me }) {
  return (
    <span
      className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-semibold text-primary-foreground"
      aria-hidden="true"
    >
      {initials(user.first_name, user.last_name)}
    </span>
  )
}

export function UserMenu() {
  const { user, logout } = useAuth()
  const [loggingOut, setLoggingOut] = useState(false)

  if (!user) return null

  const context = userContextLabel(user)
  const roleNames = [...new Set(user.roles.map((role) => role.name))]

  const handleLogout = () => {
    setLoggingOut(true)
    void logout().finally(() => setLoggingOut(false))
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          className="h-10 gap-2 px-1.5 sm:px-2"
          aria-label={`Menú de usuario: ${user.full_name}`}
          disabled={loggingOut}
        >
          <Avatar user={user} />
          <span className="hidden max-w-48 min-w-0 flex-col items-start leading-tight sm:flex">
            <span className="w-full truncate text-sm font-medium">{user.full_name}</span>
            <span className="w-full truncate text-xs font-normal text-muted-foreground">
              {context}
            </span>
          </span>
          {loggingOut ? (
            <LoaderCircle className="animate-spin text-muted-foreground" aria-hidden="true" />
          ) : (
            <ChevronsUpDown className="hidden text-muted-foreground sm:block" aria-hidden="true" />
          )}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-72">
        <DropdownMenuLabel className="flex items-center gap-3 py-2 font-normal">
          <Avatar user={user} />
          <div className="flex min-w-0 flex-col">
            <span className="truncate text-sm font-medium">{user.full_name}</span>
            <span className="truncate text-xs text-muted-foreground">{user.email}</span>
          </div>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <div className="flex flex-col gap-2 px-2 py-1.5 text-xs">
          <span className="flex items-center gap-2 text-muted-foreground">
            {user.user_type === "external" ? (
              <Building2 className="size-3.5" aria-hidden="true" />
            ) : (
              <ShieldCheck className="size-3.5" aria-hidden="true" />
            )}
            <span className="truncate text-foreground">{context}</span>
          </span>
          {roleNames.length > 0 && (
            <ul className="flex flex-wrap gap-1" aria-label="Roles">
              {roleNames.map((name) => (
                <li key={name}>
                  <Badge variant="secondary" className="font-normal">
                    {roleLabel(name)}
                  </Badge>
                </li>
              ))}
            </ul>
          )}
        </div>
        <DropdownMenuSeparator />
        <DropdownMenuItem variant="destructive" onSelect={handleLogout} disabled={loggingOut}>
          <LogOut aria-hidden="true" />
          Cerrar sesión
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
