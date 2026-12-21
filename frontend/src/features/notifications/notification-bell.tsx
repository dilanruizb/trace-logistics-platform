import { Bell } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router"

import { EmptyState, QueryError } from "@/components/data-states"
import { Button } from "@/components/ui/button"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { Skeleton } from "@/components/ui/skeleton"
import { useAuth } from "@/features/auth/auth-context"
import { NotificationItem } from "@/features/notifications/notification-item"
import {
  useMarkAllNotificationsRead,
  useMarkNotificationRead,
  useNotifications,
  useUnreadCount,
} from "@/features/notifications/use-notifications"

const RECENT = { page: 1, page_size: 8 }

/** Campana de la cabecera: contador de no leídas (sondeo cada 60 s) y últimas notificaciones. */
export function NotificationBell() {
  const { hasPermission } = useAuth()
  const allowed = hasPermission("notifications.read")
  const [open, setOpen] = useState(false)
  const unread = useUnreadCount(allowed)
  const recent = useNotifications(RECENT, { enabled: allowed && open })
  const markRead = useMarkNotificationRead()
  const markAll = useMarkAllNotificationsRead()

  if (!allowed) return null

  const count = unread.data?.unread ?? 0
  const label =
    count > 0
      ? `Notificaciones: ${count} sin leer`
      : unread.isError
        ? "Notificaciones (no se pudo actualizar el contador)"
        : "Notificaciones"

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          className="relative"
          aria-label={label}
          data-testid="notification-bell"
        >
          <Bell aria-hidden="true" />
          {count > 0 && (
            <span
              data-testid="notification-unread-count"
              className="absolute -top-0.5 -right-0.5 flex min-w-4 items-center justify-center rounded-full bg-destructive px-1 text-[10px] leading-4 font-semibold text-white"
            >
              {count > 99 ? "99+" : count}
            </span>
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-96 max-w-[calc(100vw-2rem)]">
        <div className="flex items-center justify-between border-b px-4 py-3">
          <h2 className="text-sm font-semibold">Notificaciones</h2>
          <Button
            size="xs"
            variant="ghost"
            disabled={count === 0 || markAll.isPending}
            onClick={() => markAll.mutate()}
          >
            Marcar todas como leídas
          </Button>
        </div>
        <div className="max-h-96 overflow-y-auto">
          {recent.isError ? (
            <div className="p-3">
              <QueryError
                title="No se pudieron cargar las notificaciones."
                error={recent.error}
                onRetry={() => void recent.refetch()}
                retrying={recent.isFetching}
              />
            </div>
          ) : recent.isPending ? (
            <div className="flex flex-col gap-3 p-4">
              <Skeleton className="h-4 w-48" />
              <Skeleton className="h-4 w-32" />
              <Skeleton className="h-4 w-40" />
            </div>
          ) : recent.data.items.length === 0 ? (
            <EmptyState title="No tenés notificaciones." />
          ) : (
            <ul className="divide-y">
              {recent.data.items.map((item) => (
                <NotificationItem
                  key={item.id}
                  notification={item}
                  onMarkRead={(id) => markRead.mutate(id)}
                  onNavigate={() => setOpen(false)}
                  disabled={markRead.isPending}
                />
              ))}
            </ul>
          )}
        </div>
        <div className="flex justify-between border-t px-4 py-2 text-sm">
          <Link to="/notificaciones" onClick={() => setOpen(false)} className="text-primary">
            Ver todas
          </Link>
          <Link
            to="/notificaciones/preferencias"
            onClick={() => setOpen(false)}
            className="text-muted-foreground"
          >
            Preferencias
          </Link>
        </div>
      </PopoverContent>
    </Popover>
  )
}
